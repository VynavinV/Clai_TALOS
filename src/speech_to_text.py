"""Local speech-to-text shared by every voice entry point.

requirements.txt ships faster-whisper, so that is the primary engine. Installs
that already have the older openai-whisper package keep working through the
fallback. Transcription is CPU-bound: call `transcribe` from async code and it
runs in a worker thread, so the bot keeps answering while it works.
"""

import asyncio
import logging
import os
import threading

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

            _engine = ("faster-whisper", WhisperModel(size, device="cpu", compute_type="int8"))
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
