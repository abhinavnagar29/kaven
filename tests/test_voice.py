import pytest

from core import voice


def test_transcribe_rejects_empty_audio():
    with pytest.raises(ValueError):
        voice.transcribe(b"")


def test_transcribe_rejects_oversized_audio():
    with pytest.raises(ValueError):
        voice.transcribe(b"x" * (voice.MAX_AUDIO_BYTES + 1))


def test_transcribe_joins_segments(monkeypatch, tmp_path):
    seen = {}

    class FakeSegment:
        def __init__(self, text):
            self.text = text

    class FakeModel:
        def transcribe(self, path, language=None):
            seen["path"] = path
            seen["language"] = language
            return [FakeSegment(" Hello "), FakeSegment("Asha ")], None

    monkeypatch.setattr(voice, "_model", lambda: FakeModel())
    assert voice.transcribe(b"fake audio bytes") == "Hello Asha"
    assert seen["language"] == "en"


def test_synthesize_rejects_empty_text():
    with pytest.raises(ValueError):
        voice.synthesize("   ")


def test_synthesize_prefers_the_indian_english_edge_voice(monkeypatch):
    monkeypatch.setattr(voice, "_edge_tts", lambda text: b"fake-mp3-bytes")
    assert voice.synthesize("hello") == (b"fake-mp3-bytes", "audio/mpeg")


def test_synthesize_falls_back_to_sapi_when_edge_is_unreachable(monkeypatch):
    def boom(text):
        raise OSError("no internet")

    monkeypatch.setattr(voice, "_edge_tts", boom)
    monkeypatch.setattr(voice, "_offline_tts", lambda text: b"RIFF....WAVEfake")
    assert voice.synthesize("hello") == (b"RIFF....WAVEfake", "audio/wav")


def test_offline_tts_writes_and_reads_a_wav(monkeypatch):
    class FakeEngine:
        def save_to_file(self, text, path):
            from pathlib import Path
            Path(path).write_bytes(b"RIFF....WAVEfake")

        def runAndWait(self):
            pass

    import types
    fake_pyttsx3 = types.SimpleNamespace(init=lambda: FakeEngine())
    monkeypatch.setitem(__import__("sys").modules, "pyttsx3", fake_pyttsx3)
    assert voice._offline_tts("hello") == b"RIFF....WAVEfake"
