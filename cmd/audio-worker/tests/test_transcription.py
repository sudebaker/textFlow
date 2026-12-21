from unittest.mock import MagicMock

from transcription import TranscriptionFlow

from pkg.audio_client.models import LanguageDetection, TranscriptionResult


def _whisper(detected: str = "es") -> MagicMock:
    whisper = MagicMock()
    whisper.detect_language.return_value = LanguageDetection(language=detected, probability=0.9)
    whisper.transcribe.return_value = TranscriptionResult(text="hola", language=detected)
    return whisper


def test_requested_language_skips_detection():
    """Test a language in the request is passed to the engine without detecting it."""
    whisper = _whisper()

    TranscriptionFlow(whisper=whisper).transcribe(b"audio", "a.wav", language="ru")

    whisper.detect_language.assert_not_called()
    whisper.transcribe.assert_called_once_with(
        audio_bytes=b"audio", filename="a.wav", language="ru", word_timestamps=False
    )


def test_detected_language_is_passed_to_the_engine():
    """Test the language is detected first when the request has none."""
    whisper = _whisper(detected="zh")

    result = TranscriptionFlow(whisper=whisper).transcribe(b"audio", "a.wav")

    whisper.detect_language.assert_called_once_with(b"audio", "a.wav")
    whisper.transcribe.assert_called_once_with(
        audio_bytes=b"audio", filename="a.wav", language="zh", word_timestamps=False
    )
    assert result.text == "hola"


def test_chinese_goes_to_qwen_when_deployed():
    """Test Mandarin and Cantonese are transcribed by Qwen and the rest by whisper."""
    whisper, qwen = _whisper(detected="yue"), MagicMock()
    flow = TranscriptionFlow(whisper=whisper, qwen=qwen)

    flow.transcribe(b"audio", "a.wav")

    qwen.transcribe.assert_called_once_with(
        audio_bytes=b"audio", filename="a.wav", language="yue", word_timestamps=False
    )
    whisper.transcribe.assert_not_called()
    assert {language: flow.engine_for(language) for language in ("zh", "yue", "es", "ru")} == {
        "zh": "qwen",
        "yue": "qwen",
        "es": "whisper",
        "ru": "whisper",
    }


def test_chinese_goes_to_whisper_without_qwen():
    """Test whisper transcribes Chinese when Qwen is not deployed."""
    whisper = _whisper(detected="zh")

    TranscriptionFlow(whisper=whisper).transcribe(b"audio", "a.wav")

    whisper.transcribe.assert_called_once_with(
        audio_bytes=b"audio", filename="a.wav", language="zh", word_timestamps=False
    )


def test_word_timestamps_are_passed_to_the_engine():
    """Test the request for word times reaches the engine that transcribes."""
    whisper = _whisper()

    TranscriptionFlow(whisper=whisper).transcribe(b"audio", "a.wav", language="es", word_timestamps=True)

    whisper.transcribe.assert_called_once_with(
        audio_bytes=b"audio", filename="a.wav", language="es", word_timestamps=True
    )
