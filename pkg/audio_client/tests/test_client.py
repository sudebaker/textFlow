import json
import threading
from unittest.mock import patch, MagicMock

import pytest
import requests

from pkg.audio_client.client import TranscriptionClientPool
from pkg.audio_client.exceptions import TranscriptionServiceError
from pkg.audio_client.models import AudioSegment, LanguageDetection, TranscriptionResult, Word


class TestTranscriptionClientPool:
    """Tests for TranscriptionClientPool."""

    def test_default_url(self):
        """Test default URL is used when env var not set."""
        with patch.dict("os.environ", {}, clear=False):
            client = TranscriptionClientPool("whisper", "http://whisper:9666")
            assert "http://whisper:9666" in client._urls

    def test_custom_urls(self):
        """Test custom URLs from env var."""
        with patch.dict(
            "os.environ",
            {"WHISPER_URLS": "http://whisper-1:9000,http://whisper-2:9000"},
            clear=False,
        ):
            client = TranscriptionClientPool("whisper", "http://whisper:9666")
            assert len(client._urls) == 2
            assert client._urls[0] == "http://whisper-1:9000"
            assert client._urls[1] == "http://whisper-2:9000"

    def test_round_robin_selection(self):
        """Test round-robin URL selection advances index."""
        with patch.dict(
            "os.environ",
            {"WHISPER_URLS": "http://whisper-1:9000,http://whisper-2:9000"},
            clear=False,
        ):
            client = TranscriptionClientPool("whisper", "http://whisper:9666")
            urls = []
            for _ in range(4):
                urls.append(client._next_url())
            assert urls[0] == "http://whisper-1:9000"
            assert urls[1] == "http://whisper-2:9000"
            assert urls[2] == "http://whisper-1:9000"
            assert urls[3] == "http://whisper-2:9000"

    def test_thread_safe_index(self):
        """Test thread-safe index access."""
        with patch.dict(
            "os.environ",
            {"WHISPER_URLS": "http://whisper-1:9000,http://whisper-2:9000"},
            clear=False,
        ):
            client = TranscriptionClientPool("whisper", "http://whisper:9666")
            errors = []

            def access_url():
                try:
                    for _ in range(100):
                        client._next_url()
                except Exception as e:
                    errors.append(e)

            threads = [threading.Thread(target=access_url) for _ in range(10)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            assert len(errors) == 0

    def test_transcribe_success(self, mocker):
        """Test successful transcription response parsing."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "text": "Hola mundo",
            "language": "es",
            "duration": 5.5,
            "model": "faster-whisper-large-v3-turbo",
            "segments": [
                {"start": 0.0, "end": 2.0, "text": "Hola"},
                {"start": 2.1, "end": 5.5, "text": "mundo"},
            ],
        }

        mock_post = mocker.patch("requests.post", return_value=mock_response)

        client = TranscriptionClientPool("whisper", "http://whisper:9666")
        result = client.transcribe(
            audio_bytes=b"fake audio",
            filename="test.mp3",
            language="es",
        )

        assert isinstance(result, TranscriptionResult)
        assert result.text == "Hola mundo"
        assert result.language == "es"
        assert result.duration_seconds == 5.5
        assert result.model == "faster-whisper-large-v3-turbo"
        assert len(result.segments) == 2
        assert result.segments[0].words is None
        assert mock_post.call_args.kwargs["data"] == {"language": "es"}

    def test_transcribe_with_word_timestamps(self, mocker):
        """Test the words of each segment are requested and parsed."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "text": "Hola mundo.",
            "language": "es",
            "duration": 2.0,
            "segments": [
                {
                    "start": 0.0,
                    "end": 1.2,
                    "text": "Hola mundo.",
                    "words": [{"start": 0.0, "end": 0.5, "text": " Hola"}, {"start": 0.6, "end": 1.2, "text": " mundo."}],
                },
            ],
        }
        mock_post = mocker.patch("requests.post", return_value=mock_response)

        client = TranscriptionClientPool("whisper", "http://whisper:9666")
        result = client.transcribe(audio_bytes=b"audio", filename="test.mp3", language="es", word_timestamps=True)

        assert mock_post.call_args.kwargs["data"] == {"language": "es", "word_timestamps": "true"}
        assert result.segments[0].words == [Word(0.0, 0.5, " Hola"), Word(0.6, 1.2, " mundo.")]

    def test_transcribe_failover(self, mocker):
        """Test failover: first URL returns 500, second URL succeeds."""
        mock_500 = MagicMock()
        mock_500.status_code = 500

        mock_success = MagicMock()
        mock_success.status_code = 200
        mock_success.json.return_value = {
            "text": "Transcription OK",
            "language": "en",
            "duration": 5.0,
        }

        mocker.patch(
            "requests.post",
            side_effect=[mock_500, mock_success],
        )

        with patch.dict(
            "os.environ",
            {
                "WHISPER_URLS": "http://whisper-1:8080,http://whisper-2:8080",
                "WHISPER_MAX_RETRIES": "2",
            },
            clear=False,
        ):
            client = TranscriptionClientPool("whisper", "http://whisper:9666")
            result = client.transcribe(
                audio_bytes=b"audio",
                filename="test.mp3",
            )

            assert result.text == "Transcription OK"

    def test_transcribe_max_retries_exceeded(self, mocker):
        """Test max retries exceeded raises ServiceUnavailableError."""
        mock_response = MagicMock()
        mock_response.status_code = 500
        mocker.patch("requests.post", return_value=mock_response)

        with patch.dict(
            "os.environ",
            {"WHISPER_URLS": "http://whisper-1:8080", "WHISPER_MAX_RETRIES": "1"},
            clear=False,
        ):
            client = TranscriptionClientPool("whisper", "http://whisper:9666")
            with pytest.raises(TranscriptionServiceError):
                client.transcribe(
                    audio_bytes=b"audio",
                    filename="test.mp3",
                )

    def test_read_timeout_is_not_retried(self, mocker):
        """Test a read timeout fails at once: the service is still transcribing and a retry would repeat the work."""
        mock_post = mocker.patch("requests.post", side_effect=requests.exceptions.ReadTimeout("read timed out"))

        with patch.dict("os.environ", {"WHISPER_URLS": "http://whisper-1:8080", "WHISPER_MAX_RETRIES": "3"}):
            client = TranscriptionClientPool("whisper", "http://whisper:9666")
            with pytest.raises(TranscriptionServiceError):
                client.transcribe(audio_bytes=b"audio", filename="test.mp3")

        assert mock_post.call_count == 1

    def test_connection_error_is_retried(self, mocker):
        """Test a connection error is still retried."""
        mock_success = MagicMock()
        mock_success.status_code = 200
        mock_success.json.return_value = {"text": "ok", "language": "es", "duration": 1.0}
        mock_post = mocker.patch(
            "requests.post", side_effect=[requests.exceptions.ConnectionError("refused"), mock_success]
        )
        mocker.patch("time.sleep")

        with patch.dict("os.environ", {"WHISPER_URLS": "http://whisper-1:8080", "WHISPER_MAX_RETRIES": "3"}):
            client = TranscriptionClientPool("whisper", "http://whisper:9666")
            result = client.transcribe(audio_bytes=b"audio", filename="test.mp3")

        assert result.text == "ok"
        assert mock_post.call_count == 2

    def test_transcribe_no_segments(self, mocker):
        """Test fallback to simple chunking when no segments."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "text": "Simple transcription",
            "language": "en",
            "duration": 10.0,
        }

        mocker.patch("requests.post", return_value=mock_response)

        client = TranscriptionClientPool("whisper", "http://whisper:9666")
        result = client.transcribe(
            audio_bytes=b"audio",
            filename="test.mp3",
        )

        assert result.text == "Simple transcription"
        assert result.segments is None
        assert result.model is None

    def test_timeout_config(self):
        """Test timeout is read from env."""
        with patch.dict(
            "os.environ",
            {"WHISPER_TIMEOUT": "120"},
            clear=False,
        ):
            client = TranscriptionClientPool("whisper", "http://whisper:9666")
            assert client._timeout == 120

    def test_transcribe_sends_audio_field(self, mocker):
        """Verify the multipart field name is 'audio', not 'file'."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "text": "test",
            "language": "es",
            "duration": 1.0,
        }
        mock_post = mocker.patch("requests.post", return_value=mock_response)

        client = TranscriptionClientPool("whisper", "http://whisper:9666")
        client.transcribe(audio_bytes=b"audio data", filename="test.mp3", language="es")

        call_kwargs = mock_post.call_args
        files_sent = call_kwargs.kwargs.get("files") or call_kwargs[1].get("files")
        assert "audio" in files_sent, "Must send file as 'audio', not 'file'"
        assert files_sent["audio"][0] == "test.mp3"
        assert files_sent["audio"][1] == b"audio data"

    def test_transcribe_duration_field_mapping(self, mocker):
        """Verify 'duration' from API response maps to duration_seconds in model."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "text": "test audio",
            "language": "en",
            "duration": 42.7,
        }
        mocker.patch("requests.post", return_value=mock_response)

        client = TranscriptionClientPool("whisper", "http://whisper:9666")
        result = client.transcribe(audio_bytes=b"audio", filename="test.mp3")

        assert result.duration_seconds == 42.7, (
            "duration from API response must be mapped to duration_seconds"
        )

    def test_detect_language(self, mocker):
        """Test language detection posts the audio to /detect-language and parses the answer."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"language": "es", "probability": 0.97}
        mock_post = mocker.patch("requests.post", return_value=mock_response)

        with patch.dict("os.environ", {"WHISPER_URLS": "http://whisper-1:8080"}):
            client = TranscriptionClientPool("whisper", "http://whisper:9666")
            detection = client.detect_language(audio_bytes=b"audio", filename="test.wav")

        assert detection == LanguageDetection(language="es", probability=0.97)
        assert mock_post.call_args.args[0] == "http://whisper-1:8080/detect-language"
        assert mock_post.call_args.kwargs["files"] == {"audio": ("test.wav", b"audio")}

    def test_detect_language_retries_server_errors(self, mocker):
        """Test language detection is retried like transcription when whisper answers 5xx."""
        mock_error = MagicMock()
        mock_error.status_code = 503
        mock_success = MagicMock()
        mock_success.status_code = 200
        mock_success.json.return_value = {"language": "ru", "probability": 0.8}
        mock_post = mocker.patch("requests.post", side_effect=[mock_error, mock_success])
        mocker.patch("time.sleep")

        with patch.dict("os.environ", {"WHISPER_URLS": "http://whisper-1:8080", "WHISPER_MAX_RETRIES": "3"}):
            client = TranscriptionClientPool("whisper", "http://whisper:9666")
            detection = client.detect_language(audio_bytes=b"audio", filename="test.wav")

        assert detection.language == "ru"
        assert mock_post.call_count == 2

    def test_service_name_sets_env_prefix_and_error(self, mocker):
        """Test a qwen client reads QWEN_* variables and names Qwen in its errors."""
        mocker.patch("requests.post", side_effect=requests.exceptions.ReadTimeout("read timed out"))

        with patch.dict("os.environ", {"QWEN_URLS": "http://qwen-1:8080,http://qwen-2:8080", "QWEN_TIMEOUT": "900"}):
            client = TranscriptionClientPool("qwen", "http://qwen-asr:8080")
            with pytest.raises(TranscriptionServiceError, match="^Qwen: no answer within 900s"):
                client.transcribe(audio_bytes=b"audio", filename="test.wav", language="zh")

        assert client._urls == ["http://qwen-1:8080", "http://qwen-2:8080"]

