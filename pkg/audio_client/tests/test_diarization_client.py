from unittest.mock import MagicMock, patch

import pytest
import requests

from pkg.audio_client.client import DiarizationClientPool
from pkg.audio_client.exceptions import AudioServiceError, DiarizationServiceError
from pkg.audio_client.models import DiarizationResult, SpeakerTurn

BODY = {
    "duration": 5.0,
    "model": "nemotron-3-diarization",
    "turns": [
        {"start": 0.5, "end": 2.2, "speaker": "int1"},
        {"start": 2.0, "end": 3.5, "speaker": "int2"},
    ],
}


def answer(status_code: int = 200, body: dict | None = None) -> MagicMock:
    response = MagicMock()
    response.status_code = status_code
    response.json.return_value = body
    return response


def test_diarize_posts_the_audio_and_parses_the_turns(mocker):
    """Test the audio goes to /diarize and the answer becomes a DiarizationResult."""
    post = mocker.patch("requests.post", return_value=answer(body=BODY))

    with patch.dict("os.environ", {"NEMOTRON_URLS": "http://nemotron-1:8080"}):
        result = DiarizationClientPool("nemotron", "http://nemotron:8080").diarize(b"audio", "test.wav")

    assert result == DiarizationResult(
        turns=[SpeakerTurn(0.5, 2.2, "int1"), SpeakerTurn(2.0, 3.5, "int2")],
        duration_seconds=5.0,
        model="nemotron-3-diarization",
    )
    assert post.call_args.args[0] == "http://nemotron-1:8080/diarize"
    assert post.call_args.kwargs["files"] == {"audio": ("test.wav", b"audio")}
    assert post.call_args.kwargs["data"] == {}


def test_num_speakers_is_sent_only_when_given(mocker):
    """Test the number of speakers travels as a form field when the caller gives it."""
    post = mocker.patch("requests.post", return_value=answer(body=BODY))

    DiarizationClientPool("pyannote", "http://pyannote:8080").diarize(b"audio", "test.wav", num_speakers=10)

    assert post.call_args.kwargs["data"] == {"num_speakers": "10"}


def test_server_errors_are_retried(mocker):
    """Test a 5xx answer is retried, as with the transcription services."""
    post = mocker.patch("requests.post", side_effect=[answer(503), answer(body=BODY)])
    mocker.patch("time.sleep")

    with patch.dict("os.environ", {"NEMOTRON_MAX_RETRIES": "3"}):
        result = DiarizationClientPool("nemotron", "http://nemotron:8080").diarize(b"audio", "test.wav")

    assert result.model == "nemotron-3-diarization"
    assert post.call_count == 2


def test_rejected_request_fails_without_retrying(mocker):
    """Test a 4xx answer fails at once with a diarization error."""
    post = mocker.patch("requests.post", return_value=answer(422))

    with pytest.raises(DiarizationServiceError, match="^Pyannote: request failed"):
        DiarizationClientPool("pyannote", "http://pyannote:8080").diarize(b"audio", "test.wav", num_speakers=0)

    assert post.call_count == 1


def test_timeout_raises_a_diarization_error_naming_the_service(mocker):
    """Test a client reads PYANNOTE_* variables and names pyannote in its errors."""
    mocker.patch("requests.post", side_effect=requests.exceptions.ReadTimeout("read timed out"))

    with patch.dict("os.environ", {"PYANNOTE_TIMEOUT": "600"}):
        client = DiarizationClientPool("pyannote", "http://pyannote:8080")
        with pytest.raises(DiarizationServiceError, match="^Pyannote: no answer within 600s") as error:
            client.diarize(b"audio", "test.wav")

    assert isinstance(error.value, AudioServiceError)
