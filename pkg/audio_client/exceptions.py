from pkg.shared.exceptions import ServiceUnavailableError


class AudioServiceError(ServiceUnavailableError):
    """Raised when an audio service fails after all retries."""

    def __init__(self, message: str, service: str):
        super().__init__(message, service_name=service.capitalize())


class TranscriptionServiceError(AudioServiceError):
    """Raised when a transcription service fails after all retries."""


class DiarizationServiceError(AudioServiceError):
    """Raised when a diarization service fails after all retries."""
