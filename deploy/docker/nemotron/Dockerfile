FROM python:3.12-slim

ARG CUDA=false

ENV PYTHONUNBUFFERED=1 \
    DEVICE=cpu \
    DTYPE=float32 \
    MODEL_PATH=/models/nemotron-3-diarization \
    THRESHOLD=0.5 \
    PORT=8080 \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements-torch.txt requirements.txt ./
RUN if [ "$CUDA" = "true" ]; then TORCH_INDEX=cu128; else TORCH_INDEX=cpu; fi \
    && pip install --no-cache-dir --index-url https://download.pytorch.org/whl/$TORCH_INDEX -r requirements-torch.txt \
    && pip install --no-cache-dir -r requirements.txt

COPY app ./app

HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD curl -f http://localhost:${PORT}/health || exit 1

EXPOSE 8080

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
