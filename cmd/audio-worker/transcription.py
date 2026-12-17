import logging
from typing import Optional

from pkg.audio_client.client import TranscriptionClientPool
from pkg.audio_client.models import TranscriptionResult

logger = logging.getLogger("audio-worker.transcription")

QWEN_LANGUAGES = {"zh", "yue"}


class TranscriptionFlow:
    """Transcribe an audio in the requested language, or in the detected one, with the engine for that language."""

    def __init__(self, whisper: TranscriptionClientPool, qwen: Optional[TranscriptionClientPool] = None) -> None:
        self._whisper = whisper
        self._engines = {"whisper": whisper}
        if qwen:
            self._engines["qwen"] = qwen

    def engine_for(self, language: str) -> str:
        """Name of the engine that transcribes the language: Qwen for Chinese when it is deployed, whisper otherwise."""
        if language in QWEN_LANGUAGES and "qwen" in self._engines:
            return "qwen"
        return "whisper"

    def transcribe(
        self, audio_bytes: bytes, filename: str, language: Optional[str] = None, word_timestamps: bool = False
    ) -> TranscriptionResult:
        if not language:
            detection = self._whisper.detect_language(audio_bytes, filename)
            language = detection.language
            logger.info(f"Detected language {language} with probability {detection.probability:.2f}")

        engine = self.engine_for(language)
        logger.info(f"Transcribing {filename} in {language} with {engine}")
        return self._engines[engine].transcribe(
            audio_bytes=audio_bytes, filename=filename, language=language, word_timestamps=word_timestamps
        )
