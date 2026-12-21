import os
import logging
import threading
from pathlib import Path
from tempfile import NamedTemporaryFile
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from faster_whisper import WhisperModel, decode_audio
from faster_whisper.vad import VadOptions

from app.models import DetectLanguageResponse, TranscribeResponse, HealthResponse, Segment, Word

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

DEVICE = os.getenv("DEVICE", "cpu")
COMPUTE_TYPE = os.getenv("COMPUTE_TYPE", "int8")
MODEL_SIZE = os.getenv("MODEL_SIZE", "dropbox-dash/faster-whisper-large-v3-turbo")
MODEL_PATH = os.getenv("MODEL_PATH", "/models")
MODEL_NAME = os.path.basename(MODEL_SIZE.rstrip("/"))
VAD_OPTIONS = VadOptions(min_silence_duration_ms=500)

app = FastAPI(title="textFlow Whisper", version="1.0.0")

_model = None
_lock = threading.Lock()


def get_model():
    global _model
    if _model is None:
        logger.info(f"Loading model: {MODEL_SIZE} on {DEVICE}")
        _model = WhisperModel(
            MODEL_SIZE,
            device=DEVICE,
            compute_type=COMPUTE_TYPE,
            download_root=MODEL_PATH,
            local_files_only=True,
        )
        logger.info("Model loaded successfully")
    return _model


@app.get("/health", response_model=HealthResponse)
async def health():
    return HealthResponse(
        status="healthy",
        device=DEVICE,
        model=MODEL_SIZE,
        ready=_model is not None,
    )


@app.post("/detect-language", response_model=DetectLanguageResponse)
def detect_language(
    audio: UploadFile = File(..., description="Audio file"),
):
    try:
        samples = decode_audio(audio.file)
        with _lock:
            language, probability, _ = get_model().detect_language(
                audio=samples,
                vad_filter=True,
                vad_parameters=VAD_OPTIONS,
            )
        return DetectLanguageResponse(language=language, probability=probability)
    except Exception as e:
        logger.error(f"Language detection failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Language detection failed: {str(e)}")


@app.post("/transcribe", response_model=TranscribeResponse, response_model_exclude_none=True)
def transcribe(
    audio: UploadFile = File(..., description="Audio file"),
    language: str = Form(None, description="Language code (optional)"),
    word_timestamps: bool = Form(False, description="Return the words of each segment with their times"),
):
    try:
        with NamedTemporaryFile(delete=False, suffix=".mp3") as tmp:
            tmp.write(audio.file.read())
            tmp_path = tmp.name

        try:
            segments_list = []
            full_text_parts = []

            with _lock:
                segments_iter, info = get_model().transcribe(
                    tmp_path,
                    language=language,
                    word_timestamps=word_timestamps,
                    vad_filter=True,
                    vad_parameters=VAD_OPTIONS,
                )

                for i, seg in enumerate(segments_iter):
                    segments_list.append(Segment(
                        id=i,
                        start=float(seg.start),
                        end=float(seg.end),
                        text=seg.text.strip(),
                        avg_logprob=float(seg.avg_logprob) if hasattr(seg, "avg_logprob") else 0.0,
                        words=[
                            Word(start=float(word.start), end=float(word.end), text=word.word)
                            for word in seg.words or []
                        ] if word_timestamps else None,
                    ))
                    full_text_parts.append(seg.text.strip())

            return TranscribeResponse(
                language=info.language or "unknown",
                duration=info.duration or 0.0,
                model=MODEL_NAME,
                segments=segments_list,
                text=" ".join(full_text_parts),
            )

        finally:
            Path(tmp_path).unlink(missing_ok=True)

    except Exception as e:
        logger.error(f"Transcription failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Transcription failed: {str(e)}")