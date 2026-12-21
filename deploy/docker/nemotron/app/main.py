import logging
import os
import subprocess
import threading
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Iterable, List, Tuple

import numpy as np
import torch
from fastapi import FastAPI, File, HTTPException, UploadFile
from transformers import AutoModelForAudioFrameClassification, AutoProcessor

from app.models import DiarizeResponse, HealthResponse, Turn

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

DEVICE = os.getenv("DEVICE", "cpu")
DTYPE = os.getenv("DTYPE", "float32")
MODEL_PATH = os.getenv("MODEL_PATH", "/models/nemotron-3-diarization")
MODEL_NAME = os.path.basename(MODEL_PATH.rstrip("/"))
THRESHOLD = float(os.getenv("THRESHOLD", "0.5"))
SAMPLE_RATE = 16000

app = FastAPI(title="textFlow Nemotron diarization", version="1.0.0")

_model = None
_lock = threading.Lock()


def get_model():
    global _model
    if _model is None:
        logger.info(f"Loading model: {MODEL_PATH} on {DEVICE}")
        processor = AutoProcessor.from_pretrained(MODEL_PATH)
        model = AutoModelForAudioFrameClassification.from_pretrained(MODEL_PATH, dtype=getattr(torch, DTYPE))
        _model = (processor, model.to(DEVICE).eval())
        logger.info("Model loaded successfully")
    return _model


def decode_audio(path: str) -> np.ndarray:
    """Decode any format FFmpeg reads into the 16 kHz mono samples the model expects."""
    command = ["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(SAMPLE_RATE), "-"]
    return np.frombuffer(subprocess.run(command, capture_output=True, check=True).stdout, dtype=np.float32)


def diarize_samples(samples: np.ndarray) -> List[dict]:
    """Run the model on the samples and return its speaker segments, with Start, End and Speaker."""
    processor, model = get_model()
    inputs = processor(samples, sampling_rate=SAMPLE_RATE).to(model.device, dtype=model.dtype)
    with torch.inference_mode():
        logits = model(**inputs).logits
    return processor.extract_speaker_dict(logits.float(), inputs.attention_mask, threshold=THRESHOLD)[0]


def label_turns(segments: Iterable[Tuple[float, float, object]]) -> List[Turn]:
    """Sort the turns by start and name the speakers int1, int2... in order of first appearance."""
    labels: dict = {}
    return [
        Turn(start=start, end=end, speaker=labels.setdefault(speaker, f"int{len(labels) + 1}"))
        for start, end, speaker in sorted(segments, key=lambda segment: segment[:2])
    ]


@app.get("/health", response_model=HealthResponse)
def health():
    return HealthResponse(status="healthy", device=DEVICE, model=MODEL_PATH, ready=_model is not None)


@app.post("/diarize", response_model=DiarizeResponse)
def diarize(audio: UploadFile = File(..., description="Audio file")):
    try:
        with NamedTemporaryFile(suffix=Path(audio.filename or "").suffix) as tmp:
            tmp.write(audio.file.read())
            tmp.flush()
            samples = decode_audio(tmp.name)

        with _lock:
            segments = diarize_samples(samples)

        return DiarizeResponse(
            duration=len(samples) / SAMPLE_RATE,
            model=MODEL_NAME,
            turns=label_turns((segment["Start"], segment["End"], segment["Speaker"]) for segment in segments),
        )

    except Exception as e:
        logger.error(f"Diarization failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Diarization failed: {str(e)}")
