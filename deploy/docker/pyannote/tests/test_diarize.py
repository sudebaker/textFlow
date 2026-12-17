from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

import app.main as pyannote


class FakePipeline:
    def __init__(self, tracks=None, error: Exception | None = None):
        self.tracks = tracks or []
        self.error = error
        self.calls = []

    def __call__(self, file, num_speakers):
        if self.error:
            raise self.error
        self.calls.append({"sample_rate": file["sample_rate"], "num_speakers": num_speakers})
        tracks = [(SimpleNamespace(start=start, end=end), "A", label) for start, end, label in self.tracks]
        return SimpleNamespace(speaker_diarization=SimpleNamespace(itertracks=lambda yield_label: iter(tracks)))


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(pyannote, "decode_audio", lambda path: np.zeros(5 * pyannote.SAMPLE_RATE, dtype=np.float32))
    return TestClient(pyannote.app)


def post(client, **data):
    return client.post("/diarize", files={"audio": ("audio.wav", b"audio bytes")}, data=data)


def test_diarize_returns_sorted_turns_named_by_first_appearance(client, monkeypatch):
    """Test the turns come sorted by start, with speakers named int1, int2... as they first speak."""
    pipeline = FakePipeline([(2.0, 3.5, "SPEAKER_00"), (0.5, 2.2, "SPEAKER_01"), (3.0, 4.0, "SPEAKER_01")])
    monkeypatch.setattr(pyannote, "_pipeline", pipeline)

    response = post(client)

    assert response.status_code == 200
    assert response.json() == {
        "duration": 5.0,
        "model": "pyannote-community-1",
        "turns": [
            {"start": 0.5, "end": 2.2, "speaker": "int1"},
            {"start": 2.0, "end": 3.5, "speaker": "int2"},
            {"start": 3.0, "end": 4.0, "speaker": "int1"},
        ],
    }
    assert pipeline.calls == [{"sample_rate": pyannote.SAMPLE_RATE, "num_speakers": None}]


def test_num_speakers_is_passed_to_the_pipeline(client, monkeypatch):
    """Test the number of speakers given in the request reaches the pipeline."""
    pipeline = FakePipeline()
    monkeypatch.setattr(pyannote, "_pipeline", pipeline)

    response = post(client, num_speakers="10")

    assert response.status_code == 200
    assert pipeline.calls[0]["num_speakers"] == 10


def test_num_speakers_must_be_positive(client, monkeypatch):
    """Test a number of speakers below one is rejected before running the pipeline."""
    pipeline = FakePipeline()
    monkeypatch.setattr(pyannote, "_pipeline", pipeline)

    response = post(client, num_speakers="0")

    assert response.status_code == 422
    assert pipeline.calls == []


def test_diarize_failure_returns_500(client, monkeypatch):
    """Test a pipeline error is reported as a server error."""
    monkeypatch.setattr(pyannote, "_pipeline", FakePipeline(error=RuntimeError("out of memory")))

    response = post(client)

    assert response.status_code == 500
    assert "out of memory" in response.json()["detail"]


def test_health_reports_whether_the_pipeline_is_loaded(client, monkeypatch):
    """Test health answers before the pipeline is loaded and says when it is ready."""
    monkeypatch.setattr(pyannote, "_pipeline", None)
    assert client.get("/health").json()["ready"] is False

    monkeypatch.setattr(pyannote, "_pipeline", FakePipeline())
    assert client.get("/health").json()["ready"] is True
