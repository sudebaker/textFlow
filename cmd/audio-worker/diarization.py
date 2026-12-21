import logging
from typing import Optional

from pkg.audio_client.client import DiarizationClientPool
from pkg.audio_client.models import DiarizationResult

logger = logging.getLogger("audio-worker.diarization")

MAX_NEMOTRON_SPEAKERS = 8


class DiarizationFlow:
    """Diarize an audio with Nemotron or, when more than eight speakers are expected, with pyannote and that number."""

    def __init__(
        self, nemotron: Optional[DiarizationClientPool] = None, pyannote: Optional[DiarizationClientPool] = None
    ) -> None:
        self._engines = {name: client for name, client in (("nemotron", nemotron), ("pyannote", pyannote)) if client}

    def engine_for(self, num_speakers: Optional[int] = None) -> str:
        """Name of the diarizer for the expected number of speakers; fail if that diarizer is not deployed."""
        engine = "pyannote" if num_speakers and num_speakers > MAX_NEMOTRON_SPEAKERS else "nemotron"
        if engine not in self._engines:
            raise RuntimeError(
                f"Diarization with {num_speakers or 'any number of'} speakers needs {engine}, "
                f"which is not deployed ({engine.upper()}_URLS is not set)"
            )
        return engine

    def diarize(self, audio_bytes: bytes, filename: str, num_speakers: Optional[int] = None) -> DiarizationResult:
        engine = self.engine_for(num_speakers)
        logger.info(f"Diarizing {filename} with {engine}")
        if engine == "pyannote":
            return self._engines[engine].diarize(audio_bytes, filename, num_speakers=num_speakers)
        return self._engines[engine].diarize(audio_bytes, filename)
