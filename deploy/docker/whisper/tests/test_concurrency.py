import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.main as whisper

AUDIO = {"audio": ("a.wav", b"audio")}


class BlockingModel:
    """Model that holds every call until the test releases it, counting how many run at once."""

    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.calls = 0
        self.running = 0
        self.most_running = 0
        self._guard = threading.Lock()

    def _hold(self):
        with self._guard:
            self.calls += 1
            self.running += 1
            self.most_running = max(self.most_running, self.running)
        self.started.set()
        self.release.wait(timeout=10)
        with self._guard:
            self.running -= 1

    def transcribe(self, path, **kwargs):
        self._hold()
        return iter([]), SimpleNamespace(language="es", duration=1.0)

    def detect_language(self, **kwargs):
        self._hold()
        return "es", 0.97, []


def _in_thread(call, *args, **kwargs):
    result = {}
    thread = threading.Thread(target=lambda: result.update(response=call(*args, **kwargs)), daemon=True)
    thread.start()
    return thread, result


@pytest.fixture
def model(monkeypatch):
    fake = BlockingModel()
    monkeypatch.setattr(whisper, "_model", fake)
    monkeypatch.setattr(whisper, "decode_audio", lambda file: file.read())
    return fake


def test_health_answers_while_transcribing(model):
    """Test /health responds while a transcription holds the model, as the Docker healthcheck needs."""
    with TestClient(whisper.app) as client:
        transcription, _ = _in_thread(client.post, "/transcribe", files=AUDIO)
        assert model.started.wait(timeout=5)
        health, result = _in_thread(client.get, "/health")
        health.join(timeout=2)
        answered = not health.is_alive()
        model.release.set()
        transcription.join(timeout=5)
        health.join(timeout=5)

    assert answered
    assert result["response"].json()["ready"] is True


def test_requests_use_the_model_one_at_a_time(model):
    """Test a language detection waits for the running transcription instead of sharing the model."""
    with TestClient(whisper.app) as client:
        transcription, first = _in_thread(client.post, "/transcribe", files=AUDIO)
        assert model.started.wait(timeout=5)
        detection, second = _in_thread(client.post, "/detect-language", files=AUDIO)
        time.sleep(0.5)
        model.release.set()
        transcription.join(timeout=5)
        detection.join(timeout=5)

    assert first["response"].status_code == 200
    assert second["response"].status_code == 200
    assert model.calls == 2
    assert model.most_running == 1
