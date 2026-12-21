from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

import app.main as nemotron


class FakeInputs(dict):
    def to(self, device, dtype=None):
        return self

    @property
    def attention_mask(self):
        return self["attention_mask"]


class FakeProcessor:
    def __init__(self, segments=None, error: Exception | None = None):
        self.segments = segments or []
        self.error = error
        self.calls = []

    def __call__(self, samples, sampling_rate):
        if self.error:
            raise self.error
        self.calls.append({"samples": len(samples), "sampling_rate": sampling_rate})
        return FakeInputs(input_features="features", attention_mask="mask")

    def extract_speaker_dict(self, logits, attention_mask, threshold):
        self.calls.append({"logits": logits, "attention_mask": attention_mask, "threshold": threshold})
        return [self.segments]


class FakeModel:
    device = "cpu"
    dtype = "float32"

    def __call__(self, input_features, attention_mask):
        return SimpleNamespace(logits=SimpleNamespace(float=lambda: "logits"))


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(nemotron, "decode_audio", lambda path: np.zeros(5 * nemotron.SAMPLE_RATE, dtype=np.float32))
    return TestClient(nemotron.app)


def post(client):
    return client.post("/diarize", files={"audio": ("audio.wav", b"audio bytes")})


def test_diarize_returns_sorted_turns_named_by_first_appearance(client, monkeypatch):
    """Test the turns come sorted by start, with speakers named int1, int2... as they first speak."""
    processor = FakeProcessor(
        [
            {"Start": 2.0, "End": 3.5, "Speaker": 0},
            {"Start": 0.5, "End": 2.2, "Speaker": 3},
            {"Start": 3.0, "End": 4.0, "Speaker": 3},
        ]
    )
    monkeypatch.setattr(nemotron, "_model", (processor, FakeModel()))

    response = post(client)

    assert response.status_code == 200
    assert response.json() == {
        "duration": 5.0,
        "model": "nemotron-3-diarization",
        "turns": [
            {"start": 0.5, "end": 2.2, "speaker": "int1"},
            {"start": 2.0, "end": 3.5, "speaker": "int2"},
            {"start": 3.0, "end": 4.0, "speaker": "int1"},
        ],
    }
    assert processor.calls == [
        {"samples": 5 * nemotron.SAMPLE_RATE, "sampling_rate": nemotron.SAMPLE_RATE},
        {"logits": "logits", "attention_mask": "mask", "threshold": nemotron.THRESHOLD},
    ]


def test_diarize_without_speech_returns_no_turns(client, monkeypatch):
    """Test audio where nobody speaks gives an empty list of turns."""
    monkeypatch.setattr(nemotron, "_model", (FakeProcessor([]), FakeModel()))

    response = post(client)

    assert response.status_code == 200
    assert response.json() == {"duration": 5.0, "model": "nemotron-3-diarization", "turns": []}


def test_diarize_failure_returns_500(client, monkeypatch):
    """Test a model error is reported as a server error."""
    monkeypatch.setattr(nemotron, "_model", (FakeProcessor(error=RuntimeError("out of memory")), FakeModel()))

    response = post(client)

    assert response.status_code == 500
    assert "out of memory" in response.json()["detail"]


def test_health_reports_whether_the_model_is_loaded(client, monkeypatch):
    """Test health answers before the model is loaded and says when it is ready."""
    monkeypatch.setattr(nemotron, "_model", None)
    assert client.get("/health").json()["ready"] is False

    monkeypatch.setattr(nemotron, "_model", (FakeProcessor(), FakeModel()))
    assert client.get("/health").json()["ready"] is True
