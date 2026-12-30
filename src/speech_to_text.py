"""Local speech-to-text shared by every voice entry point.

requirements.txt ships faster-whisper, so that is the primary engine. Installs
that already have the older openai-whisper package keep working through the
fallback. Transcription is CPU-bound: call `transcribe` from async code and it
runs in a worker thread, so the bot keeps answering while it works.
"""

import asyncio
import logging
import os
import re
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
_OPEN_WORDS = 2
_FIRST_GUESS_S = 0.8


def _words(text: str) -> list[str]:
    """Words for comparing: no case, no punctuation."""
    return [re.sub(r"[^\w']", "", w).lower() for w in text.split()]


def _loops(text: str) -> bool:
    """Whether the model got stuck, as in "add an x add an x add an x"."""
    words = _words(text)
    for n in range(1, len(words) // 3 + 1):
        times = 3 if n > 1 else 5  # "no no no" is something people say
        run = 0
        for i in range(n, len(words)):
            run = run + 1 if words[i] == words[i - n] else 0
            if run >= n * (times - 1):
                return True
    return False


def _transcribe_window(pcm: bytes, language: str, hint: str, prefix: str = "", final: bool = False) -> str:
    """Transcribe up to ~28 s of 16 kHz mono PCM, continuing from `prefix`.

    The normal call pads every clip to 30 s, so three words cost as much as a
    paragraph. While someone is talking, only the audio there is gets encoded,
    which is several times faster. The model needs some room after the last
    word though: with less than about 3 s it starts repeating itself.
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
    frames = 3000 if final else min(3000, max(800, int(seconds * 100) + 300)) // 2 * 2
    with _run_lock:
        features = model.feature_extractor(audio)[:, :frames]
        if features.shape[1] < frames:
            features = np.pad(features, ((0, 0), (0, frames - features.shape[1])))
        tokenizer = Tokenizer(model.hf_tokenizer, model.model.is_multilingual, task="transcribe", language=language)
        prompt = model.get_prompt(tokenizer, tokenizer.encode(f" {hint}") if hint else [], without_timestamps=True, prefix=prefix or None)
        result = model.model.generate(
            model.encode(features), [prompt], beam_size=5 if final else 1,
            # Room for fast speech, but not for a runaway loop. The limit counts the prompt.
            max_length=min(448, len(prompt) + 24 + int(seconds * 9)),
        )[0]
    text = tokenizer.decode([t for t in result.sequences_ids[0] if t < tokenizer.eot])
    # A trailing dash is a word that was cut off mid-way.
    # (The result starts with `prefix`.)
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
    """Growing audio in, best text so far out.

    Words still heard the same way a second later are kept, and it carries on
    from them, so only the last few words change while someone is talking.
    `text(final=True)` listens to everything again, more carefully.
    """

    def __init__(self, language: str = "en", hint: str = ""):
        self.pcm = bytearray()
        self._language = language
        self._hint = hint
        self._settled = ""  # text of the audio before _offset
        self._offset = 0
        self._kept = ""
        self._last = ""
        self._earlier: tuple[int, list[str]] = (0, [])  # audio length, words heard

    def text(self, final: bool = False) -> str:
        """Blocking."""
        window = _WINDOW_S * BYTES_PER_S
        while len(self.pcm) - self._offset > window:
            chunk = bytes(self.pcm[self._offset: self._offset + window])
            cut = _quietest_cut(chunk)
            self._settled = f"{self._settled} {self._transcribe(chunk[:cut], final=True)}".strip()
            self._offset += cut
            self._kept = self._last = ""
            self._earlier = (len(self.pcm), [])
        tail = bytes(self.pcm[self._offset:])
        if final:
            return f"{self._settled} {self._transcribe(tail, final=True) or self._last}".strip()
        # Half a word sounds like some other word: wait for a little more.
        if len(self.pcm) < _FIRST_GUESS_S * BYTES_PER_S:
            return ""
        heard = self._transcribe(tail, prefix=self._kept)
        if heard:
            self._keep(heard)
            self._last = heard
        return f"{self._settled} {self._last}".strip()

    def _keep(self, heard: str) -> None:
        length, before = self._earlier
        if len(self.pcm) - length < BYTES_PER_S:
            return
        now = _words(heard)
        self._earlier = (len(self.pcm), now)
        same = 0
        while same < min(len(before), len(now)) and before[same] == now[same]:
            same += 1
        # The newest words may still be cut short, so they stay open.
        same = min(same, len(now) - _OPEN_WORDS)
        if same > len(_words(self._kept)):
            self._kept = " ".join(heard.split()[:same]).rstrip(".,;:!?…")

    def _transcribe(self, pcm: bytes, prefix: str = "", final: bool = False) -> str:
        """Empty when there is nothing to hear, or nothing sensible."""
        if len(pcm) < BYTES_PER_S * 3 // 10:
            return ""
        text = _transcribe_window(pcm, self._language, self._hint, prefix, final)
        if _loops(text) and final:
            text = _transcribe_window(pcm, self._language, "", "", final)
        return "" if _loops(text) else text
