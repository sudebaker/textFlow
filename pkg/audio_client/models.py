from dataclasses import dataclass
from typing import Optional


@dataclass
class Word:
    start: float
    end: float
    text: str


@dataclass
class AudioSegment:
    start: float
    end: float
    text: str
    speaker: Optional[str] = None
    words: Optional[list[Word]] = None


@dataclass
class LanguageDetection:
    language: str
    probability: float


@dataclass
class TranscriptionResult:
    text: str
    language: Optional[str] = None
    duration_seconds: Optional[float] = None
    model: Optional[str] = None
    segments: Optional[list[AudioSegment]] = None


@dataclass
class SpeakerTurn:
    start: float
    end: float
    speaker: str


@dataclass
class DiarizationResult:
    turns: list[SpeakerTurn]
    duration_seconds: Optional[float] = None
    model: Optional[str] = None
