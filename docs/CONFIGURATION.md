# textFlow — Configuration Reference

> Fuente: `.env.example` + `deploy/docker/docker-compose.yml` / `docker-compose.gpu.yml`.
> Dead variables explícitamente marcadas; si una env no aparece aquí es que no se lee.
> Unverified: revisar con `rg -n "os.getenv|env:"` antes de publicar nuevas env.

## Núcleo

| Variable | Default | Tipo | Valores | Servicio | Efecto | Recomendación |
|---|---|---|---|---|---|---|
| `HF_HUB_OFFLINE` | `1` | bool | `1` air-gapped | todos | `huggingface_hub` no toca internet | **no cambiar** en prod |
| `TRANSFORMERS_OFFLINE` | `1` | bool | `1` | todos | transformers sólo local | **no cambiar** |
| `MODELS_PATH` | `../../models` | path | host path | `models-sync` | staging que `make models-sync` copia al volumen `models-data` (los servicios ya no lo montan) | prod: `../models` |
| `RABBITMQ_URL` | `amqp://…@rabbitmq:5672/` | url | `amqp://` | todos | broker | nunca `guest:guest` en prod |
| `REDIS_URL` | `redis://redis:6379` | url | `redis://` | todos | estado + pub/sub + artifact refs | sin ACL abierta |
| `HTTP_PORT` | `8080` | int | 1024+ | orchestrator | API + `/metrics` | detrás de reverse-proxy |
| `LOG_LEVEL` | `info` | enum | `debug/info/warn/error` | todos | verbosidad | prod `info` |

Los modelos se montan desde el volumen compartido `models-data`
(`make models-sync`); `entities-worker` usa `HF_HOME=/models/huggingface_cache`,
`whisper` `MODEL_PATH=/models/whisper`, `qwen-asr` (solo GPU)
`ASR_MODEL_PATH=/models/qwen3-asr-1.7b` y `ALIGNER_MODEL_PATH=/models/qwen3-forcedaligner-0.6b`,
`nemotron` y `pyannote` `MODEL_PATH=/models/nemotron-3-diarization` y
`MODEL_PATH=/models/pyannote-community-1`,
y `docling` `DOCLING_SERVE_ARTIFACTS_PATH=/models/docling`.

## Admisión y límites

| Variable | Default | Servicio | Efecto |
|---|---|---|---|
| `API_KEY` | vacío (auth off) | orchestrator | si se define, exige `X-API-Key` en cada request |
| `INGESTION_RATE_LIMIT` / `INGESTION_RATE_BURST` | `10` / `20` | orchestrator | token bucket de admisión (429 al superar) |
| `MAX_CONCURRENT_JOBS` | `30` | orchestrator | jobs activos máximos (503 al superar) |
| `QUEUE_DEPTH_REJECT_THRESHOLD` | `500` | orchestrator | profundidad de cola que activa 503 |
| `JOB_TIMEOUT` | `60m` | orchestrator | tiempo máximo por job |
| `MAX_DOCUMENT_SIZE_MB` | `10` | orchestrator | tamaño máximo de documento |
| `QUEUE_MAX_LENGTH` | `1000` | RabbitMQ | `x-max-length`; `0` = sin límite |
| `UPLOAD_PATH` / `RESULTS_PATH` | `/app/data/...` | orchestrator | rutas de uploads y resultados |

`ALLOW_LOCAL_URLS` está declarada en `internal/config` pero **no se aplica**:
la validación SSRF bloquea rangos privados siempre.

## Docling / Extraction

| Variable | Default | Servicio | Notas |
|---|---|---|---|
| `DOCLING_DEVICE` | `auto` → CPU | extraction-worker, docling | CPU dev; GPU override `cuda` (`docker-compose.gpu.yml`) |
| `DOCLING_NUM_THREADS` | `4` | docling | hilos Docling |
| `EXTRACTION_CONCURRENCY` | `5` | extraction-worker | jobs Docling en paralelo (async polling, no bloquea) |
| `PREFETCH_COUNT` | `5` | RabbitMQ qos | fallback alias de `EXTRACTION_CONCURRENCY` |
| `EXIFTOOL_PATH` / `EXIFTOOL_TIMEOUT` | `/usr/bin/exiftool`, `10s` | extraction-worker | exiftool deep via `asyncio.to_thread`; timeout anti-cuelgue |
| `DOCLING_DO_OCR` / `DOCLING_OCR_ENGINE` | `false` / `rapidocr` | extraction-worker | §14: no activar globalmente; solo escaneados |
| `MAX_SPREADSHEET_ROWS` | `2000` | orchestrator | spreadsheet guard |

## Vision quality gate (extracción visual)

| Variable | Default | Servicio | Notas |
|---|---|---|---|
| `VISION_OCR_ENABLED` | `false` | extraction-worker | master switch del fallback; off hasta calibrar |
| `VISION_GATE_ENABLED` | `true` | extraction-worker | gate log-only (observa/logs, no cambia salida) |
| `VISION_OCR_URL` | `http://vision-ocr:8080` | extraction-worker | servicio vision-ocr (solo si enabled) |
| `VISION_OCR_TIMEOUT` | `120` s | extraction-worker | timeout HTTP por página |
| `VISION_OCR_MAX_PAGES_PER_DOCUMENT` | `50` | extraction-worker | presupuesto páginas Vision/doc |
| `VISION_OCR_MAX_SECONDS_PER_DOCUMENT` | `900` s | extraction-worker | presupuesto segundos Vision/doc |
| `VISION_OCR_MAX_CONCURRENCY` | `4` | extraction-worker | semáforo cliente |
| `VISION_OCR_IMAGE_DPI` | `200` | extraction-worker | DPI render pypdfium2 (bench: 120/200/300) |
| `VISION_MIN_CHARS_PER_PAGE` | `100` | extraction-worker | threshold gate página/doc (calibrar F.3) |
| `VISION_IMAGE_PLACEHOLDER_RATIO_MAX` | `0.3` | extraction-worker | ratio placeholders → suspect |
| `VISION_GARBAGE_RATIO_MAX` | `0.2` | extraction-worker | ratio basura (cid:/ufffd) → suspect |
| `VISION_LLM_BASE_URL` / `VISION_LLM_MODEL` | `http://vllm-minicpm:8000` / `minicpm-v-4.5` | vision-ocr | backend-agnóstico; en dev puede apuntar a cualquier servidor OpenAI-compatible |

## Embeddings / Entities / Metadata

| Variable | Default | Servicio | Notas |
|---|---|---|---|
| `EMBEDDINGS_DEVICE` | `cpu` | legacy | solo lo usan los benchmarks; el worker remoto no carga modelo |
| `EMBEDDING_BATCH_SIZE_GPU` | `64` | embeddings-worker | bench 32/64/96/128 (GPU); `*_CPU=2` |
| `ENTITIES_DEVICE` | vacío (auto) | entities-worker | `cuda` explícito |
| `GLINER_BATCH_SIZE` | `16` | entities-worker | `chunks/model call` — no confundir con `EXTRACTION_CONCURRENCY` |
| `ENTITY_TYPES` / `ENTITY_THRESHOLD_*` | `PERSON,ORGANIZATION,…` | entities-worker | umbrales por label |
| `DEDUPLICATION_ENABLED` | `false` | entities-worker | `FUZZY_MATCH_THRESHOLD=0.85` solo si `true` |
| `REGEX_ENTITY_EXTRACTOR_URL` | `http://regex-entity-extractor:8081` | entities-worker | paralelizado con GLiNER |

## Inference (facts per chunk)

| Variable | Default | Servicio | Notas |
|---|---|---|---|
| `INFERENCE_BASE_URL` | — (requerido) | inference-worker | OpenAI-compat (vLLM/Ollama) — sin fallback; el worker falla al arrancar si falta |
| `INFERENCE_MODEL` | — (requerido) | inference-worker | debe coincidir con el modelo cargado en el LLM |
| `INFERENCES_QUEUE` | `inferences` | inference-worker | activada por `-f` / `feature_extras` |
| `INFERENCE_BATCH_ENABLED/SIZE/TIMEOUT_MS` | `true/3/500` | inference-worker | cache `INFERENCE_CACHE_*`, `MAX_CHUNK_WORDS=5000` |
| `INFERENCE_ADAPTIVE_ENABLED` + `MAX/MIN_CONCURRENCY, TIMEOUT_DECAY, COOLDOWN` | `false/16/1/2/30` | inference-worker | OFF hasta benchmarks GPU; `INFERENCE_LLM_TIMEOUT=60`, `RETRIES=2` |

## Audio / Image

| Variable | Default | Servicio | Notas |
|---|---|---|---|
| `WHISPER_MODEL` | `dropbox-dash/faster-whisper-large-v3-turbo` | whisper | cualquier modelo de faster-whisper presente en `MODEL_PATH=/models/whisper` |
| `WHISPER_DEVICE / COMPUTE_TYPE` | `cpu / int8` | whisper | el overlay GPU fija `DEVICE=cuda` y mantiene `int8` |
| `WHISPER_URLS`, `TIMEOUT`, `MAX_RETRIES` | `http://whisper:8080`, `300`, `3` | audio-worker | detección de idioma y transcripción |
| `QWEN_URLS`, `TIMEOUT`, `MAX_RETRIES` | `http://qwen-asr:8080`, `300`, `3` | audio-worker | solo con el overlay GPU; sin `QWEN_URLS`, el chino va a whisper |
| `DEVICE / DTYPE / CHUNK_SECONDS` | `cuda / bfloat16 / 30` | qwen-asr | trozos de 30 s; con trozos largos el modelo puede perder texto |
| `NEMOTRON_URLS`, `TIMEOUT`, `MAX_RETRIES` | `http://nemotron:8080`, `300`, `3` | audio-worker | diarización con `diarize=true`. Sin `NEMOTRON_URLS`, `diarize=true` hace fallar el trabajo |
| `PYANNOTE_URLS`, `TIMEOUT`, `MAX_RETRIES` | `http://pyannote:8080`, `300`, `3` | audio-worker | diarización con `num_speakers` > 8. Sin `PYANNOTE_URLS`, esos trabajos fallan. En CPU, pyannote tarda lo que dura el audio y hasta el doble mientras whisper transcribe a la vez: sube `PYANNOTE_TIMEOUT` para audios de más de un par de minutos |
| `DEVICE / DTYPE / THRESHOLD` | `cpu / float32 / 0.5` | nemotron | el overlay GPU construye con `CUDA=true` y fija `DEVICE=cuda`. `THRESHOLD`: probabilidad mínima para dar por activo a un hablante en una trama |
| `DEVICE` | `cpu` | pyannote | el overlay GPU construye con `CUDA=true` y fija `DEVICE=cuda` |
| `PREFETCH_COUNT` | `10` (el compose no lo fija) | audio-worker | whisper, qwen-asr, nemotron y pyannote atienden de una en una y la espera cuenta para el timeout: con audios largos, `PREFETCH_COUNT=1` deja la cola en RabbitMQ |
| `AUDIO_CHUNK_MAX_CHARS` / `MAX_AUDIO_SIZE_MB` | `1500 / 500` | audio-worker | |
| `MULTIMODAL_LLM_URLS / TIMEOUT / RETRIES` | `http://multimodal-llm:8000 / 120 / 3` | image-worker | pool del servicio image-analyzer (`/analyze` y `/describe`) |
| `OCR_BASE_URL / OCR_MODEL` | `http://host.docker.internal:11434 / gemma4:e4b` | image-analyzer | backend LLM para OCR (`/analyze`) |
| `IMAGE_BASE_URL / IMAGE_MODEL` | fallback a `OCR_*` | image-analyzer | backend LLM para descripción (`/describe`); vacío = usar el de OCR |
| `MAX_IMAGE_DIM / CACHE_TTL_SECONDS` | `1024 / 86400` | image-analyzer | resize y caché por hash |
| `IMAGE_QUEUE / AUDIO_QUEUE` | `image / audio` | image/audio-worker | reemplazadas por `image_replaces_extraction` / `audio_replaces_extraction` |

## Embeddings (remotos)

| Variable | Default | Servicio | Notas |
|---|---|---|---|
| `EMBEDDINGS_BASE_URL` | — (requerido) | embeddings-worker, completion-worker | OpenAI-compat `POST /v1/embeddings`; sin fallback local |
| `EMBEDDINGS_MODEL` | — (requerido) | embeddings/completion-worker | agnóstico: el modelo que sirvas (p.ej. `BAAI/bge-m3` 1024 dims u `nomic-embed-text` 768) |
| `EMBEDDINGS_TIMEOUT / MAX_RETRIES / BATCH_SIZE` | `30 / 3 / 32` | cliente | reintentos con backoff |
| `EMBEDDINGS_CACHE_TTL_SECONDS` | `604800` (7d) | cliente | caché `emb:{sha256(model+text)}` |
| `EMBEDDINGS_DIMENSION` | — (requerido) | cliente | validación de vectores: debe coincidir con lo que tu backend devuelve |

## RabbitMQ / Recursos

| Variable | Default | Notas |
|---|---|---|
| `EXTRACT_QUEUE / EMBEDDINGS_QUEUE / ENTITIES_QUEUE / METADATA_QUEUE` | `extract_text …` | `PIPELINE_CONFIG_PATH=/app/configs/pipeline.json` define el routing real |
| `PREFETCH_COUNT` | `5` | qos por worker |
| `MAX_RETRIES` / `DELAYED_EXCHANGE_ENABLED` | `3 / true` | `document_processor_delayed` plugin vs `nack(requeue)` fallback |
| `RESOURCE_MANAGER_PORT` / `GPU_MONITORING_ENABLED` | `9090 / false` | nvidia-smi opcional |

**Verificación antes de publicar:** `make docs` o script CI que cruce `grep -n os.getenv .env.example` → envs en tablas. Variables marcadas *dead* en Compose/`make` pero no leídas desde código deben eliminarse o documentarse como `deprecated`.
