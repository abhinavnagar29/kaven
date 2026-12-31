"""Voice in and out (ADR 022). Whisper (faster-whisper, CPU, offline) turns speech into text.
For speech, Microsoft's free Edge neural voices (edge-tts) give a natural Indian-English voice
(neither Windows nor eSpeak has a good one offline); if that's unreachable (no
internet), it falls back to an offline voice via pyttsx3 (SAPI on Windows, eSpeak on Linux). Access control is the
same password gate as everything else (ADR 020) -- "only my voice" is enforced by being logged
in, not by a voice-print; see that ADR for why.
"""
from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

MODEL_SIZE = "base"  # small enough for this laptop's CPU; "small" is more accurate but slower
MAX_AUDIO_BYTES = 10 * 1024 * 1024  # ~a few minutes of compressed speech
TTS_VOICE = "en-IN-PrabhatNeural"  # Indian English, male; "en-IN-NeerjaNeural" is female

_whisper = None


def _model():
    global _whisper
    if _whisper is None:
        from faster_whisper import WhisperModel
        _whisper = WhisperModel(MODEL_SIZE, device="cpu", compute_type="int8")
    return _whisper


def transcribe_file(path: Path) -> str:
    """Transcribe an audio or video file already on disk (faster-whisper decodes just the audio track
    from a video container itself, no ffmpeg step needed). No size cap -- this is for trusted local
    files, not untrusted HTTP uploads; see transcribe()."""
    segments, _ = _model().transcribe(str(path), language="en")
    return " ".join(s.text.strip() for s in segments).strip()


def transcribe(audio: bytes, suffix: str = ".webm") -> str:
    if not audio:
        raise ValueError("no audio received")
    if len(audio) > MAX_AUDIO_BYTES:
        raise ValueError("that recording is too long")
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        f.write(audio)
        path = Path(f.name)
    try:
        return transcribe_file(path)
    finally:
        path.unlink(missing_ok=True)


def _edge_tts(text: str) -> bytes:
    import edge_tts

    async def go() -> bytes:
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
            path = Path(f.name)
        try:
            await edge_tts.Communicate(text, TTS_VOICE).save(str(path))
            return path.read_bytes()
        finally:
            path.unlink(missing_ok=True)

    return asyncio.run(go())


def _offline_tts(text: str) -> bytes:
    import pyttsx3

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        path = Path(f.name)
    try:
        engine = pyttsx3.init()
        engine.save_to_file(text, str(path))
        engine.runAndWait()
        return path.read_bytes()
    finally:
        path.unlink(missing_ok=True)


def synthesize(text: str) -> tuple[bytes, str]:
    """Returns (audio bytes, mime type): mp3 from the Indian-English voice when reachable, else wav."""
    text = text.strip()
    if not text:
        raise ValueError("no text to speak")
    try:
        return _edge_tts(text), "audio/mpeg"
    except Exception:  # noqa: BLE001 - no internet, voice unreachable, etc.: fall back, don't fail the reply
        return _offline_tts(text), "audio/wav"
