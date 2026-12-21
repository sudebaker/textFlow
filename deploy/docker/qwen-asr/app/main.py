import logging
import os
import subprocess
import threading
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import qwen_asr.inference.qwen3_asr as qwen_inference
import torch
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from qwen_asr import Qwen3ASRModel

from app.models import HealthResponse, TranscribeResponse
from app.segments import attach_text, split_sentences

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

DEVICE = os.getenv("DEVICE", "cuda")
DTYPE = os.getenv("DTYPE", "bfloat16")
ASR_MODEL_PATH = os.getenv("ASR_MODEL_PATH", "/models/qwen3-asr-1.7b")
ALIGNER_MODEL_PATH = os.getenv("ALIGNER_MODEL_PATH", "/models/qwen3-forcedaligner-0.6b")
ASR_MODEL_NAME = os.path.basename(ASR_MODEL_PATH.rstrip("/"))
CHUNK_SECONDS = float(os.getenv("CHUNK_SECONDS", "30"))
BATCH_SIZE = int(os.getenv("BATCH_SIZE", "8"))
MAX_NEW_TOKENS = int(os.getenv("MAX_NEW_TOKENS", "2048"))
SAMPLE_RATE = 16000

LANGUAGES = {
    "ar": "Arabic",
    "cs": "Czech",
    "da": "Danish",
    "de": "German",
    "el": "Greek",
    "en": "English",
    "es": "Spanish",
    "fa": "Persian",
    "fi": "Finnish",
    "fr": "French",
    "hi": "Hindi",
    "hu": "Hungarian",
    "id": "Indonesian",
    "it": "Italian",
    "ja": "Japanese",
    "ko": "Korean",
    "mk": "Macedonian",
    "ms": "Malay",
    "nl": "Dutch",
    "pl": "Polish",
    "pt": "Portuguese",
    "ro": "Romanian",
    "ru": "Russian",
    "sv": "Swedish",
    "th": "Thai",
    "tl": "Filipino",
    "tr": "Turkish",
    "vi": "Vietnamese",
    "yue": "Cantonese",
    "zh": "Chinese",
}
LANGUAGE_CODES = {name: code for code, name in LANGUAGES.items()}

qwen_inference.MAX_FORCE_ALIGN_INPUT_SECONDS = CHUNK_SECONDS

app = FastAPI(title="textFlow Qwen3-ASR", version="1.0.0")

_model = None
_lock = threading.Lock()


def get_model():
    global _model
    if _model is None:
        logger.info(f"Loading model: {ASR_MODEL_PATH} on {DEVICE}")
        dtype = getattr(torch, DTYPE)
        device_map = "cuda:0" if DEVICE == "cuda" else "cpu"
        _model = Qwen3ASRModel.from_pretrained(
            ASR_MODEL_PATH,
            forced_aligner=ALIGNER_MODEL_PATH,
            forced_aligner_kwargs={"dtype": dtype, "device_map": device_map},
            max_inference_batch_size=BATCH_SIZE,
            max_new_tokens=MAX_NEW_TOKENS,
            dtype=dtype,
            device_map=device_map,
        )
        logger.info("Model loaded successfully")
    return _model


def decode_audio(path: str) -> np.ndarray:
    """Decode any format FFmpeg reads into the 16 kHz mono samples the model expects."""
    command = ["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(SAMPLE_RATE), "-"]
    return np.frombuffer(subprocess.run(command, capture_output=True, check=True).stdout, dtype=np.float32)


@app.get("/health", response_model=HealthResponse)
def health():
    return HealthResponse(status="healthy", device=DEVICE, model=ASR_MODEL_PATH, ready=_model is not None)


@app.post("/transcribe", response_model=TranscribeResponse, response_model_exclude_none=True)
def transcribe(
    audio: UploadFile = File(..., description="Audio file"),
    language: str = Form(None, description="Language code (optional)"),
    word_timestamps: bool = Form(False, description="Return the words of each segment with their times"),
):
    if language and language not in LANGUAGES:
        raise HTTPException(status_code=400, detail=f"Unsupported language: {language}")

    try:
        with NamedTemporaryFile(suffix=Path(audio.filename or "").suffix) as tmp:
            tmp.write(audio.file.read())
            tmp.flush()
            samples = decode_audio(tmp.name)

        with _lock:
            result = get_model().transcribe(
                audio=(samples, SAMPLE_RATE),
                language=LANGUAGES.get(language),
                return_time_stamps=True,
            )[0]

        items = result.time_stamps.items if result.time_stamps is not None else []
        segments = split_sentences(attach_text(result.text, items), with_words=word_timestamps)
        return TranscribeResponse(
            language=language or LANGUAGE_CODES.get(result.language.split(",")[0], "unknown"),
            duration=len(samples) / SAMPLE_RATE,
            model=ASR_MODEL_NAME,
            segments=segments,
            text=" ".join(segment.text for segment in segments),
        )

    except Exception as e:
        logger.error(f"Transcription failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Transcription failed: {str(e)}")
