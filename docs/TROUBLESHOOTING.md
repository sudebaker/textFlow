# textFlow — Troubleshooting

## Docker / Compose

- **Imagen no encontrada en air-gapped.** Verifica `dist/images/*.tar.gz` + `MANIFEST.txt` (digests). Carga: `for f in images/*.tar.gz; do docker load < "$f"; done`. Validación previa: `bash verify-bundle.sh`.
- **Permisos `permission denied` en volúmenes.** `artifacts-data` y `uploads-data` requieren `chmod`. Recrea: `docker compose down -v && up -d`.
- **`docker compose config` falla.** `MODELS_PATH` no set cuando cargas `docker-compose.yml` fuera de `deploy/docker` → usa `MODELS_PATH=/tmp docker compose config`.

## GPU

- **`nvidia-smi` no visible en host.** Instala driver NVIDIA + `nvidia-container-toolkit`. Test: `nvidia-smi` y `docker run --rm --gpus all nvidia/cuda:12.8.0-base nvidia-smi`.
- **GPU no visible dentro del contenedor.** `docker info | grep -i runtime` debe listar `nvidia`. Si usas `runtime: nvidia` vacío en nuevo Docker, cambia a `deploy: resources: reservations: devices:` (CDI).
- **`nvidia-uvm` major 511 vs 510 (`CUDA unknown error`).** Usa el workaround documentado en `docs/GPU.md` (bind-mount devices + `nvidia-smi` bin) — no uses `--gpus` en ese host.
- **`OSError: CUDA not available` en Docling/health.** `DOCLING_DEVICE` quedó en `cpu`. Con override: `docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d docling`.
- **OOM (Docling/workers).** Baja `DOCLING_PERF_PAGE_BATCH_SIZE` o `EXTRACTION_CONCURRENCY`, o `EMBEDDING_BATCH_SIZE_GPU`. Monitor `VRAM` en Grafana (`textflow-overview`).
- **vLLM no arranca o `qwen-asr` se queda sin memoria.** `vllm-minicpm` reserva el 85 % de la GPU. Ver «Reparto de la memoria de la GPU» en `docs/GPU.md`.

## Modelos

- **`HF_HUB_OFFLINE=1` pero intenta acceder a Hugging Face.** Algún env quedó en `false` o `local_files_only=False` en el loader. Busca el modelo faltante en `docker compose logs entities-worker | grep -i "http\|hub"`.
- **`Tokenizer incorrecto / modelo corrupto`.** Valida los archivos `required` del catálogo (`deploy/docker/download_models.py`, `snapshot_complete` + `models/MANIFEST.txt` sha256). Re-descarga: `MODELS=<gliner|whisper|qwen-asr|docling> make setup-models`.
- **whisper no encuentra el modelo.** `WHISPER_MODEL` no coincide con lo descargado en `models/whisper/` (por defecto `dropbox-dash/faster-whisper-large-v3-turbo`). Re-descarga con `MODELS=whisper make setup-models` + `make models-sync`, o alinea `WHISPER_MODEL`.
- **Volumen sin modelos.** Ejecuta `make models-sync` (copia el staging `MODELS_PATH` al volumen `models-data`) y verifica con `make models-verify` / `docker inspect textflow-docling | grep -A2 Mounts`.

## Audio

- **`404` en `/detect-language` y el trabajo de audio falla.** La imagen de `whisper` es anterior a la del audio-worker. Reconstruye y despliega los dos juntos.
- **El chino lo transcribe whisper aunque haya GPU.** El audio-worker no tiene `QWEN_URLS`: arranca con `docker-compose.gpu.yml`, que define `qwen-asr` y esa variable.
- **`400 invalid_language` al subir.** `language` no es uno de los códigos que admite faster-whisper (`es`, `ru`, `zh`…). Sin `language`, el idioma se detecta.
- **Timeouts con varios audios largos.** `whisper`, `qwen-asr`, `nemotron` y `pyannote` atienden de una en una y la espera cuenta para su `*_TIMEOUT`. Pon `PREFETCH_COUNT=1` en el audio-worker para que esperen en RabbitMQ.
- **`400 invalid_num_speakers` al subir.** `num_speakers` debe ser un entero ≥ 1 y solo se admite con `diarize=true`.
- **Con `diarize=true` el trabajo falla con `… needs nemotron, which is not deployed (NEMOTRON_URLS is not set)`.** El audio-worker no tiene `NEMOTRON_URLS`: despliega con `deploy/docker/docker-compose.yml`, que define `nemotron` y `pyannote` y sus `*_URLS`.
- **Con `num_speakers` > 8 el trabajo falla con `… needs pyannote, which is not deployed`.** Despliega `pyannote` y su modelo (`HF_TOKEN=<token> MODELS=pyannote make setup-models` + `make models-sync`), o no pases `num_speakers` (Nemotron encuentra hasta 8 hablantes).
- **Timeout de pyannote en CPU.** Sin GPU, pyannote tarda lo que dura el audio, y hasta el doble mientras whisper transcribe a la vez; `PYANNOTE_TIMEOUT` es de 300 s: súbelo (p. ej. `1800`) para audios de más de un par de minutos con `num_speakers` > 8.
- **`The diarization found no speech in a transcript with words`.** El diarizador no encontró voz en un audio en el que el motor sí transcribió palabras (audio muy corto o casi sin voz). Repite sin `diarize`.
- **`pyannote: acceso restringido` al descargar.** Acepta las condiciones de `pyannote/speaker-diarization-community-1` en Hugging Face y repite con `HF_TOKEN` en el entorno.

## Docling

- **Fallback a CPU aunque GPU esté disponible.** Imagen sin CUDA (`docling-serve:latest` vs `cu128-0.12.0`). Usa el override GPU y confirma `docker inspect textflow-docling | grep -i cuda`.
- **Artifacts ausentes (`FileNotFoundError` en docling).** `models/docling/` no existe y el mount apunta a vacío. Ejecuta `MODELS=docling make setup-models` (extrae los artifacts desde la imagen con `deploy/scripts/extract_docling.sh`).
- **OCR no produce texto en escaneado.** `DOCLING_DO_OCR=false` por defecto — escanéalo con `ocr` explícito o activa `DOCLING_DO_OCR=true` para ese profile. `DOCLING_OCR_ENGINE=rapidocr` con backend Torch solo si hay GPU (§14).
- **`exiftool` timeout 10s / no instalado.** `extract_metadata_deep` ya degrada silenciosamente (fast metadata preservado). Verifica `exiftool -ver` en `extraction-worker`.

## RabbitMQ / Redis

- **Colas acumuladas (`queue_depth` crece, 0 consumers).** Args DLX inconsistentes entre Go y Python: `x-dead-letter-exchange` debe coincidir en `internal/broker/rabbitmq.go:declareQueue`, `pkg/worker_common/{base,async_base,rabbitmq_*}.py`. Síntoma: `PRECONDITION_FAILED` en logs.
- **Backlog no drena.** `AdmissionController` rechaza (`503 queue_depth`) cuando `ia_text_queue_depth > QueueDepthRejectThreshold`. Sube threshold o escala workers.
- **Retries infinitos / DLQ lleno.** `MAX_RETRIES=3`, `DELAYED_EXCHANGE_ENABLED=true` requiere plugin `rabbitmq_delayed_message_exchange`. Sin plugin → fallback `nack(requeue=True)` + `sleep`.
- **Job stuck `pending/processing` sin avanzar.** `CompletionWorker.ExpireStuckJobs` solo expira `pending/processing/extracting` a nivel job; `ZCard active_jobs` nunca baja → wait drain antes de migrar DAG. Revisa `orchestrator:job:{id}:steps` + `orchestrator:job:{id}:error`.

## LLM (Ollama / vLLM)

- **`INFERENCE_BASE_URL` no disponible / `502`.** Verifica `curl http://<INFERENCE_BASE_URL>/v1/models` y que `INFERENCE_MODEL` coincide con `vllm serve --model`. `ollama list` en host. Sin estas variables el worker falla al arrancar (no hay fallback).
- **`LLM call timed out` / saturación.** Sube `INFERENCE_LLM_TIMEOUT` / `INFERENCE_TIMEOUT_DECAY_FACTOR`, baja `INFERENCE_MAX_CONCURRENCY`, o escala `INFERENCE_WORKER_REPLICAS`. Métrica `inference_worker_in_flight`.
- **Inference facts vacíos / calidad baja.** `INFERENCE_MODEL` no es instruct (`qwen3-coder` vs `bge`): inference requiere un modelo instruct. Prueba prompt directo con `curl -X POST $INFERENCE_BASE_URL/v1/chat/completions`.
- **Embeddings fallan / `EmbeddingsServiceError`.** Verifica `EMBEDDINGS_BASE_URL` (`POST /v1/embeddings`) y `EMBEDDINGS_MODEL`; no hay fallback local. Un fallo total tumba el job; uno parcial deja `embeddings_degraded: true`.
- **`image_description` vacío.** Comprueba `IMAGE_BASE_URL`/`IMAGE_MODEL` en image-analyzer (si están vacíos usa el backend OCR) y el endpoint `POST /describe`.
- **Modelo vision no devuelve OCR.** El endpoint `POST /analyze` (`deploy/docker/image-analyzer`) hace resize `MAX_IMAGE_DIM=1024` y cache `image:{sha}` + prompt+model (§1 p1 fix). Purga `redis-cli DEL "image:<digest>"`.
