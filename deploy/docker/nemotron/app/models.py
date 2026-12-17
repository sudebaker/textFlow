from typing import List

from pydantic import BaseModel, Field


class Turn(BaseModel):
    start: float = Field(..., description="Start time in seconds")
    end: float = Field(..., description="End time in seconds")
    speaker: str = Field(..., description="Speaker label: int1, int2... in order of first appearance")


class DiarizeResponse(BaseModel):
    duration: float = Field(..., description="Audio duration in seconds")
    model: str = Field(..., description="Model that diarized the audio")
    turns: List[Turn] = Field(..., description="Speaker turns sorted by start; they overlap when people talk at once")


class HealthResponse(BaseModel):
    status: str
    device: str
    model: str
    ready: bool
