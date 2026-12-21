# textFlow — Compatibility Matrix

Leer junto a `docs/MODELS.md` (qué se descarga) y `docs/GPU.md` (cómo se valida la GPU).

| Componente | Versión fijada | CUDA / Runtime | Python | Driver mínimo / OS | Notas |
|---|---|---|---|---|---|
| Docling-serve (CPU) | `quay.io/docling-project/docling-serve:latest` | — | — | — | artifacts externos `models/docling/` si CPU |
| Docling-serve (GPU) | `quay.io/docling-project/docling-serve:cu128-0.12.0` | CUDA 12.8 | — | Host CUDA 12.8 compatible | Override `deploy/docker/docker-compose.gpu.yml` |
| Faster-Whisper | `faster-whisper==1.2.1`, `ctranslate2==4.9.0`; `dropbox-dash/faster-whisper-large-v3-turbo` | CPU `int8` / CUDA `int8` (cuBLAS 12.8, imagen con `CUDA=true`) | `python:3.10-slim` (whisper) | `ffmpeg`; GPU: host compatible con CUDA 12.8 | `MODEL_SIZE=$WHISPER_MODEL`, `MODEL_PATH=/models/whisper` |
| Qwen3-ASR | `qwen-asr==0.0.6`, `torch==2.11.0+cu128`; `Qwen/Qwen3-ASR-1.7B@7278e1e` + `Qwen/Qwen3-ForcedAligner-0.6B@c7cbfc2` | solo CUDA, `bfloat16` (overlay GPU) | `python:3.12-slim` (qwen-asr) | `ffmpeg`; host compatible con CUDA 12.8; probado con driver 570 en una L40 | `ASR_MODEL_PATH`, `ALIGNER_MODEL_PATH` |
| Nemotron 3 Diarization | `transformers==5.22.2`, `librosa==1.0.1`, `torch==2.11.0` (CPU, o `+cu128` con `CUDA=true`); `nvidia/Nemotron-3-Diarization@52a4326` | CPU / CUDA (overlay GPU), `float32` | `python:3.12-slim` (nemotron) | `ffmpeg`; GPU: host compatible con CUDA 12.8; el modelo declara soporte desde Ampere | `MODEL_PATH`; hasta 8 hablantes |
| pyannote community-1 | `pyannote.audio==4.0.7`, `torch==2.11.0` y `torchaudio==2.11.0` (CPU, o `+cu128` con `CUDA=true`), `torchcodec==0.11.1`; `pyannote/speaker-diarization-community-1@3533c8c` | CPU / CUDA (overlay GPU) | `python:3.12-slim` (pyannote) | `ffmpeg`; GPU: host compatible con CUDA 12.8 | `MODEL_PATH`; acceso restringido (`HF_TOKEN` al descargar); torchcodec avisa al arrancar de que no encuentra `libnvrtc.so.13` (no afecta: el audio llega decodificado) |
| GLiNER / DeBERTa | `urchade/gliner_small-v2.1` + `microsoft/deberta-v3-small` | CPU / CUDA (entities-worker) | 3.11 | `torch` compatible con CUDA | Validados con `Glb ner.from_pretrained` `local_files_only=True` |
| BGE-M3 | `BAAI/bge-m3` (remoto) | backend externo | 3.11 | — | `POST /v1/embeddings` (`EMBEDDINGS_BASE_URL`/`EMBEDDINGS_MODEL`/`EMBEDDINGS_DIMENSION`); sin modelo local |
| Image / Inference LLM | `OCR_MODEL` + `IMAGE_MODEL` + `INFERENCE_MODEL` en sus `*_BASE_URL` (Ollama/vLLM) | externo al bundle | — | — | OpenAI-compat `/v1/chat/completions` (image resize `MAX_IMAGE_DIM=1024`) |
| RabbitMQ | `rabbitmq:3.13-management` | — | — | — | deriva de `deploy/docker/docker-compose.yml` (no `3.12`) |
| Redis | `redis:7-alpine` | — | — | — | `maxmemory 1GB + noeviction` |
| Prometheus / Grafana / exporter | `prom/prometheus:v2.53.0`, `grafana/grafana:11.1.0`, `oliver006/redis_exporter:v1.67.0` | — | — | — | scrape `orchestrator:8080/metrics`, workers `8001-8006` |

Actualizar esta matriz cuando se pinne un nuevo digest (`dist/MANIFEST.txt` es la fuente de verdad del bundle concreto).
