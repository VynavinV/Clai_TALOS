"""Local speech-to-text shared by every voice entry point.

requirements.txt ships faster-whisper, so that is the primary engine. Installs
that already have the older openai-whisper package keep working through the
fallback. Transcription is CPU-bound: call `transcribe` from async code and it
runs in a worker thread, so the bot keeps answering while it works.
"""

import asyncio
import logging
import os
import tempfile
import threading
import wave

logger = logging.getLogger("talos.stt")

INSTALL_HINT = "Voice transcription not available. Install it with: pip install faster-whisper"

_engine: tuple[str, object] | None = None
_load_lock = threading.Lock()
# One transcription at a time: the models are not safe to share across threads.
_run_lock = threading.Lock()


class SpeechToTextUnavailable(RuntimeError):
    """No transcription engine could be loaded."""


def _load_engine() -> tuple[str, object]:
    global _engine
    with _load_lock:
        if _engine is not None:
            return _engine
        size = os.getenv("TALOS_WHISPER_SIZE", "base").strip() or "base"
        try:
            from faster_whisper import WhisperModel

            _engine = ("faster-whisper", WhisperModel(
                size, device="cpu", compute_type="int8", cpu_threads=min(8, os.cpu_count() or 4)))
        except ImportError:
            try:
                import whisper

                _engine = ("openai-whisper", whisper.load_model(size))
            except ImportError as exc:
                raise SpeechToTextUnavailable(INSTALL_HINT) from exc
        logger.info("Loaded %s model (%s)", _engine[0], size)
        return _engine


def transcribe_file(path: str, language: str | None = None) -> str:
    """Transcribe an audio file (blocking). Raises SpeechToTextUnavailable."""
    name, model = _load_engine()
    with _run_lock:
        if name == "faster-whisper":
            # segments is a generator: the work happens while it is consumed.
            segments, _info = model.transcribe(path, language=language)
            return " ".join(s.text.strip() for s in segments).strip()
        result = model.transcribe(path, language=language, fp16=False)
        return str(result.get("text", "")).strip()


async def transcribe(path: str, language: str | None = None) -> str:
    """Transcribe without blocking the event loop."""
    return await asyncio.to_thread(transcribe_file, path, language)


# ---------------------------------------------------------------------------
# Live dictation
# ---------------------------------------------------------------------------

SAMPLE_RATE = 16000
BYTES_PER_S = SAMPLE_RATE * 2
# Whisper hears at most 30 s at once. Past this much, the older part is settled.
_WINDOW_S = 24


def _transcribe_window(pcm: bytes, language: str, beam_size: int, hint: str) -> str:
    """Transcribe up to ~28 s of 16 kHz mono PCM.

    The normal call pads every clip to 30 s, so three words cost as much as a
    paragraph. Encoding only the audio there is makes a short clip several
    times faster, which is what lets words appear while someone is talking.
    """
    import numpy as np

    name, model = _load_engine()
    if name != "faster-whisper":
        return _transcribe_wav(pcm, language)
    from faster_whisper.tokenizer import Tokenizer
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    audio = np.frombuffer(pcm[: len(pcm) // 2 * 2], np.int16).astype(np.float32) / 32768
    # Whisper invents a sentence when it is given silence or noise, so it only
    # gets the part with a voice in it.
    speech = get_speech_timestamps(audio, VadOptions(threshold=0.4, min_speech_duration_ms=150))
    if not speech:
        return ""
    audio = audio[speech[0]["start"]: speech[-1]["end"] + SAMPLE_RATE // 5]
    seconds = len(audio) / SAMPLE_RATE
    frames = min(3000, int(seconds * 100) + 100) // 2 * 2
    with _run_lock:
        features = model.feature_extractor(audio)[:, :frames]
        if features.shape[1] < frames:
            features = np.pad(features, ((0, 0), (0, frames - features.shape[1])))
        tokenizer = Tokenizer(model.hf_tokenizer, model.model.is_multilingual, task="transcribe", language=language)
        prompt = model.get_prompt(tokenizer, tokenizer.encode(f" {hint}") if hint else [], without_timestamps=True)
        result = model.model.generate(
            model.encode(features), [prompt], beam_size=beam_size,
            # Room for fast speech, but not for a runaway loop. The limit counts the prompt.
            max_length=min(448, len(prompt) + 24 + int(seconds * 9)),
        )[0]
    text = tokenizer.decode([t for t in result.sequences_ids[0] if t < tokenizer.eot])
    # A trailing dash is a word that was cut off mid-way.
    return text.strip().rstrip("-–—").rstrip()


def _transcribe_wav(pcm: bytes, language: str) -> str:
    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        with wave.open(path, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(SAMPLE_RATE)
            out.writeframes(pcm[: len(pcm) // 2 * 2])
        return transcribe_file(path, language)
    finally:
        os.unlink(path)


def _quietest_cut(pcm: bytes) -> int:
    """Byte offset of the quietest 0.2 s in the second half of a window, so a
    long dictation is split between words and not through one."""
    import numpy as np

    samples = np.abs(np.frombuffer(pcm, np.int16).astype(np.float32))
    step = SAMPLE_RATE // 5
    start = len(samples) // 2 // step
    blocks = samples[: len(samples) // step * step].reshape(-1, step).mean(axis=1)
    return int(start + blocks[start:].argmin()) * step * 2 + step


class Dictation:
    """Growing audio in, best text so far out."""

    def __init__(self, language: str = "en", hint: str = ""):
        self.pcm = bytearray()
        self._language = language
        self._hint = hint
        self._settled = ""
        self._offset = 0

    def text(self, final: bool = False) -> str:
        """Blocking. Quick guess while talking, more careful once `final`."""
        window = _WINDOW_S * BYTES_PER_S
        while len(self.pcm) - self._offset > window:
            chunk = bytes(self.pcm[self._offset: self._offset + window])
            cut = _quietest_cut(chunk)
            self._settled = f"{self._settled} {self._transcribe(chunk[:cut], 5)}".strip()
            self._offset += cut
        tail = self._transcribe(bytes(self.pcm[self._offset:]), 5 if final else 1)
        return f"{self._settled} {tail}".strip()

    def _transcribe(self, pcm: bytes, beam_size: int) -> str:
        if len(pcm) < BYTES_PER_S * 3 // 10:
            return ""
        return _transcribe_window(pcm, self._language, beam_size, self._hint)
