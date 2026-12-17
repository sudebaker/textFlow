from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

import app.main as qwen


class FakeModel:
    def __init__(self, error: Exception | None = None):
        self.calls = []
        self.error = error

    def transcribe(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        items = [
            SimpleNamespace(text=char, start_time=i * 0.2, end_time=i * 0.2 + 0.2) for i, char in enumerate("你好再见")
        ]
        return [SimpleNamespace(language="Chinese", text="你好。再见。", time_stamps=SimpleNamespace(items=items))]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(qwen, "decode_audio", lambda path: np.zeros(2 * qwen.SAMPLE_RATE, dtype=np.float32))
    return TestClient(qwen.app)


def test_transcribe_returns_the_whisper_contract(client, monkeypatch):
    """Test the response has the fields of whisper's, with sentence segments and their texts joined by spaces."""
    model = FakeModel()
    monkeypatch.setattr(qwen, "_model", model)

    response = client.post("/transcribe", files={"audio": ("audio.wav", b"audio bytes")}, data={"language": "zh"})

    assert response.status_code == 200
    assert response.json() == {
        "language": "zh",
        "duration": 2.0,
        "model": "qwen3-asr-1.7b",
        "segments": [
            {"id": 0, "start": 0.0, "end": 0.4, "text": "你好。", "avg_logprob": 0.0},
            {"id": 1, "start": 0.4, "end": 0.8, "text": "再见。", "avg_logprob": 0.0},
        ],
        "text": "你好。 再见。",
    }
    assert model.calls[0]["language"] == "Chinese"
    assert model.calls[0]["audio"][1] == qwen.SAMPLE_RATE
    assert model.calls[0]["return_time_stamps"] is True


def test_transcribe_returns_words_when_requested(client, monkeypatch):
    """Test each segment returns the aligned words that rebuild its text."""
    monkeypatch.setattr(qwen, "_model", FakeModel())

    response = client.post(
        "/transcribe",
        files={"audio": ("audio.wav", b"audio bytes")},
        data={"language": "zh", "word_timestamps": "true"},
    )

    segments = response.json()["segments"]
    assert segments[0]["words"] == [
        {"start": 0.0, "end": 0.2, "text": "你"},
        {"start": 0.2, "end": 0.4, "text": "好。"},
    ]
    assert ["".join(word["text"] for word in segment["words"]) for segment in segments] == ["你好。", "再见。"]


def test_language_is_detected_when_not_given(client, monkeypatch):
    """Test the language detected by the model is returned as a code."""
    model = FakeModel()
    monkeypatch.setattr(qwen, "_model", model)

    response = client.post("/transcribe", files={"audio": ("audio.wav", b"audio bytes")})

    assert response.json()["language"] == "zh"
    assert model.calls[0]["language"] is None


def test_unsupported_language_returns_400(client, monkeypatch):
    """Test a language the model does not know is rejected before transcribing."""
    model = FakeModel()
    monkeypatch.setattr(qwen, "_model", model)

    response = client.post("/transcribe", files={"audio": ("audio.wav", b"audio bytes")}, data={"language": "eu"})

    assert response.status_code == 400
    assert model.calls == []


def test_transcription_failure_returns_500(client, monkeypatch):
    """Test a model error is reported as a server error."""
    monkeypatch.setattr(qwen, "_model", FakeModel(error=RuntimeError("broken")))

    response = client.post("/transcribe", files={"audio": ("audio.wav", b"audio bytes")}, data={"language": "zh"})

    assert response.status_code == 500
