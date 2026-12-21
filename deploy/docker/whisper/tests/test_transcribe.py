from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.main as whisper


def _word(text, start, end):
    return SimpleNamespace(word=text, start=start, end=end)


class FakeModel:
    def __init__(self):
        self.calls = []

    def transcribe(self, path, **kwargs):
        self.calls.append(kwargs)
        words = [_word(" Buenas", 0.5, 0.9), _word(" tardes.", 0.9, 1.4)] if kwargs["word_timestamps"] else None
        segment = SimpleNamespace(start=0.5, end=1.4, text=" Buenas tardes.", avg_logprob=-0.2, words=words)
        return iter([segment]), SimpleNamespace(language="es", duration=2.0)


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(whisper, "_model", fake)
    return fake


def test_transcribe_without_words_keeps_the_response(model):
    """Test the default request asks for no word times and the segments carry no words."""
    response = TestClient(whisper.app).post(
        "/transcribe", files={"audio": ("a.wav", b"audio")}, data={"language": "es"}
    )

    assert response.status_code == 200
    assert response.json() == {
        "language": "es",
        "duration": 2.0,
        "model": "faster-whisper-large-v3-turbo",
        "segments": [{"id": 0, "start": 0.5, "end": 1.4, "text": "Buenas tardes.", "avg_logprob": -0.2}],
        "text": "Buenas tardes.",
    }
    assert model.calls[0]["word_timestamps"] is False


def test_transcribe_returns_words_when_requested(model):
    """Test each segment returns its words, whose texts joined rebuild the segment text."""
    response = TestClient(whisper.app).post(
        "/transcribe", files={"audio": ("a.wav", b"audio")}, data={"language": "es", "word_timestamps": "true"}
    )

    segment = response.json()["segments"][0]
    assert segment["words"] == [
        {"start": 0.5, "end": 0.9, "text": " Buenas"},
        {"start": 0.9, "end": 1.4, "text": " tardes."},
    ]
    assert "".join(word["text"] for word in segment["words"]).strip() == segment["text"]
    assert model.calls[0]["word_timestamps"] is True
