import logging
import os
import subprocess
import threading
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Iterable, List, Optional, Tuple

import numpy as np
import torch
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from pyannote.audio import Pipeline

from app.models import DiarizeResponse, HealthResponse, Turn

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

DEVICE = os.getenv("DEVICE", "cpu")
MODEL_PATH = os.getenv("MODEL_PATH", "/models/pyannote-community-1")
MODEL_NAME = os.path.basename(MODEL_PATH.rstrip("/"))
SAMPLE_RATE = 16000

app = FastAPI(title="textFlow pyannote diarization", version="1.0.0")

_pipeline = None
_lock = threading.Lock()


def get_pipeline():
    global _pipeline
    if _pipeline is None:
        logger.info(f"Loading pipeline: {MODEL_PATH} on {DEVICE}")
        pipeline = Pipeline.from_pretrained(Path(MODEL_PATH))
        if pipeline is None:
            raise RuntimeError(f"Could not load the pyannote pipeline from {MODEL_PATH}")
        _pipeline = pipeline.to(torch.device(DEVICE))
        logger.info("Pipeline loaded successfully")
    return _pipeline


def decode_audio(path: str) -> np.ndarray:
    """Decode any format FFmpeg reads into the 16 kHz mono samples the pipeline expects."""
    command = ["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(SAMPLE_RATE), "-"]
    return np.frombuffer(subprocess.run(command, capture_output=True, check=True).stdout, dtype=np.float32)


def diarize_samples(samples: np.ndarray, num_speakers: Optional[int]) -> List[Tuple[float, float, str]]:
    """Run the pipeline on the samples and return its speaker turns as start, end and label."""
    waveform = torch.from_numpy(samples.copy()).unsqueeze(0)
    output = get_pipeline()({"waveform": waveform, "sample_rate": SAMPLE_RATE}, num_speakers=num_speakers)
    return [
        (segment.start, segment.end, label)
        for segment, _, label in output.speaker_diarization.itertracks(yield_label=True)
    ]


def label_turns(segments: Iterable[Tuple[float, float, object]]) -> List[Turn]:
    """Sort the turns by start and name the speakers int1, int2... in order of first appearance."""
    labels: dict = {}
    return [
        Turn(start=start, end=end, speaker=labels.setdefault(speaker, f"int{len(labels) + 1}"))
        for start, end, speaker in sorted(segments, key=lambda segment: segment[:2])
    ]


@app.get("/health", response_model=HealthResponse)
def health():
    return HealthResponse(status="healthy", device=DEVICE, model=MODEL_PATH, ready=_pipeline is not None)


@app.post("/diarize", response_model=DiarizeResponse)
def diarize(
    audio: UploadFile = File(..., description="Audio file"),
    num_speakers: Optional[int] = Form(None, ge=1, description="Number of speakers; found on its own when not given"),
):
    try:
        with NamedTemporaryFile(suffix=Path(audio.filename or "").suffix) as tmp:
            tmp.write(audio.file.read())
            tmp.flush()
            samples = decode_audio(tmp.name)

        with _lock:
            segments = diarize_samples(samples, num_speakers)

        return DiarizeResponse(duration=len(samples) / SAMPLE_RATE, model=MODEL_NAME, turns=label_turns(segments))

    except Exception as e:
        logger.error(f"Diarization failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Diarization failed: {str(e)}")
