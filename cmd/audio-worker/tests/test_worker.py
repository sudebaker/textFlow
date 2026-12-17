import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
import worker
from diarization import DiarizationFlow

from pkg.audio_client.exceptions import DiarizationServiceError
from pkg.audio_client.models import (
    AudioSegment,
    DiarizationResult,
    SpeakerTurn,
    TranscriptionResult,
    Word,
)
from pkg.worker_common.artifact_store import FSStore, resolve_text

PIPELINE_CONFIG = Path(__file__).resolve().parents[3] / "configs" / "pipeline.json"


@pytest.fixture
def audio_worker(monkeypatch):
    monkeypatch.setenv("PIPELINE_CONFIG_PATH", str(PIPELINE_CONFIG))
    monkeypatch.setattr(worker.BaseAsyncWorker, "__init__", lambda self, **kwargs: None)
    return worker.AudioWorker


def test_chunker_uses_configured_size(audio_worker, monkeypatch):
    """Test the chunker takes its size from AUDIO_CHUNK_MAX_CHARS."""
    monkeypatch.setattr(worker, "AUDIO_CHUNK_MAX_CHARS", 900)

    assert audio_worker().chunker.max_chars == 900


def test_qwen_is_used_only_when_configured(audio_worker, monkeypatch):
    """Test Chinese goes to Qwen only when QWEN_URLS points to a deployed service."""
    monkeypatch.delenv("QWEN_URLS", raising=False)
    assert audio_worker().transcription.engine_for("zh") == "whisper"

    monkeypatch.setenv("QWEN_URLS", "http://qwen-asr:8080")
    assert audio_worker().transcription.engine_for("zh") == "qwen"


class FakeTranscription:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def transcribe(self, audio_bytes, filename, language=None, word_timestamps=False):
        self.calls.append(word_timestamps)
        return self.result


class FakeDiarizer:
    def __init__(self, turns=(), error=None):
        self.turns = list(turns)
        self.error = error
        self.calls = []

    def diarize(self, audio_bytes, filename, num_speakers=None):
        self.calls.append(num_speakers)
        if self.error:
            raise self.error
        return DiarizationResult(turns=self.turns, duration_seconds=3.0, model="nemotron-3-diarization")


def transcript():
    words = [
        Word(start=0.1, end=0.5, text=" Muy"),
        Word(start=0.5, end=1.4, text=" bien."),
        Word(start=1.7, end=2.2, text=" Buenas"),
        Word(start=2.2, end=2.8, text=" tardes"),
    ]
    segment = AudioSegment(start=0.1, end=2.8, text="Muy bien. Buenas tardes", words=words)
    return TranscriptionResult(text=segment.text, language="es", model="whisper", segments=[segment])


def prepared_worker(audio_worker, nemotron=None, pyannote=None):
    instance = audio_worker()
    instance.transcription = FakeTranscription(transcript())
    instance.diarization = DiarizationFlow(nemotron=nemotron, pyannote=pyannote)
    return instance


def test_without_diarization_the_transcript_is_kept(audio_worker):
    """Test a job without diarize transcribes without words and never calls the diarizer."""
    nemotron = FakeDiarizer()
    instance = prepared_worker(audio_worker, nemotron=nemotron)

    result, diarization = asyncio.run(instance._transcribe({}, b"audio"))

    assert diarization is None
    assert [s.text for s in result.segments] == ["Muy bien. Buenas tardes"]
    assert instance.transcription.calls == [False]
    assert nemotron.calls == []


def test_with_diarization_each_segment_has_one_speaker(audio_worker):
    """Test a diarized job transcribes with words and rebuilds the segments and the text by speaker."""
    turns = [SpeakerTurn(start=0.0, end=1.5, speaker="int1"), SpeakerTurn(start=1.6, end=3.0, speaker="int2")]
    instance = prepared_worker(audio_worker, nemotron=FakeDiarizer(turns))

    result, diarization = asyncio.run(instance._transcribe({"diarize": True}, b"audio"))

    assert diarization.model == "nemotron-3-diarization"
    assert [(s.speaker, s.text) for s in result.segments] == [("int1", "Muy bien."), ("int2", "Buenas tardes")]
    assert result.text == "Muy bien. Buenas tardes"
    assert instance.transcription.calls == [True]


def test_a_diarizer_failure_fails_the_job(audio_worker):
    """Test a diarization error is raised instead of returning a transcript without speakers."""
    error = DiarizationServiceError("request failed", "nemotron")
    instance = prepared_worker(audio_worker, nemotron=FakeDiarizer(error=error))

    with pytest.raises(DiarizationServiceError):
        asyncio.run(instance._transcribe({"diarize": True}, b"audio"))


@pytest.mark.parametrize(
    "message, deployed",
    [
        ({"diarize": True, "num_speakers": 12}, {"nemotron": FakeDiarizer()}),
        ({"diarize": True}, {}),
    ],
)
def test_a_missing_diarizer_fails_before_transcribing(audio_worker, message, deployed):
    """Test the job fails without spending a transcription when the diarizer it needs is not deployed."""
    instance = prepared_worker(audio_worker, **deployed)

    with pytest.raises(RuntimeError, match="not deployed"):
        asyncio.run(instance._transcribe(message, b"audio"))
    assert instance.transcription.calls == []


def test_diarizers_are_used_only_when_configured(audio_worker, monkeypatch):
    """Test each diarizer is available only when its URLS variable points to a deployed service."""
    monkeypatch.delenv("NEMOTRON_URLS", raising=False)
    monkeypatch.setenv("PYANNOTE_URLS", "http://pyannote:8080")

    with pytest.raises(RuntimeError, match="needs nemotron"):
        audio_worker().diarization.engine_for(None)
    assert audio_worker().diarization.engine_for(12) == "pyannote"


def test_segments_are_saved_in_the_artifact_store(audio_worker, monkeypatch, tmp_path):
    """Test the segments go to the artifact store and Redis keeps only their reference."""
    store = FSStore(str(tmp_path / "artifacts"))
    monkeypatch.setattr(worker, "STORE", store)
    monkeypatch.setattr(worker, "UPLOAD_PATH", str(tmp_path))
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"audio")
    turns = [SpeakerTurn(start=0.0, end=1.5, speaker="int1"), SpeakerTurn(start=1.6, end=3.0, speaker="int2")]
    instance = prepared_worker(audio_worker, nemotron=FakeDiarizer(turns))
    instance._redis_client = MagicMock()
    instance._event_bus = MagicMock()
    instance._channel = MagicMock()
    instance._channel.default_exchange.publish = AsyncMock()
    instance.jobs_total = MagicMock()

    asyncio.run(instance.process_message({"job_id": "job-1", "document_path": str(audio), "diarize": True}))

    ref = next(
        call.args[2]
        for call in instance.redis_client.setex.call_args_list
        if call.args[0] == "orchestrator:job:job-1:audio_segments"
    )
    assert ref.startswith("sha256:")
    assert json.loads(resolve_text(store, ref)) == [
        {"start": 0.1, "end": 1.4, "start_offset": 0, "end_offset": 9, "speaker": "int1", "text": "Muy bien."},
        {"start": 1.7, "end": 2.8, "start_offset": 10, "end_offset": 23, "speaker": "int2", "text": "Buenas tardes"},
    ]
