from typing import List, Optional
from pydantic import BaseModel, Field


class Word(BaseModel):
    start: float = Field(..., description="Start time in seconds")
    end: float = Field(..., description="End time in seconds")
    text: str = Field(..., description="Word with the space before it and its punctuation")


class Segment(BaseModel):
    id: int = Field(0, description="Segment ID")
    start: float = Field(..., description="Start time in seconds")
    end: float = Field(..., description="End time in seconds")
    text: str = Field(..., description="Segment text")
    avg_logprob: float = Field(0.0, description="Average log probability")
    words: Optional[List[Word]] = Field(None, description="Words of the segment, only when requested")


class TranscribeResponse(BaseModel):
    language: str = Field(..., description="Detected language")
    duration: float = Field(..., description="Audio duration in seconds")
    model: str = Field(..., description="Model that transcribed the audio")
    segments: List[Segment]
    text: str = Field(..., description="Full transcription text")


class DetectLanguageResponse(BaseModel):
    language: str = Field(..., description="Detected language code")
    probability: float = Field(..., description="Probability of the detected language")


class HealthResponse(BaseModel):
    status: str
    device: str
    model: str
    ready: bool