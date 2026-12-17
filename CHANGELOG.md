# Changelog

Todos los cambios notables de textFlow se documentan aquí.

El formato está basado en [Keep a Changelog](https://keepachangelog.com/es/1.1.0/),
y este proyecto adhiere a [Semantic Versioning](https://semver.org/lang/es/).

## [Unreleased]

### Added
- Audio: detección de idioma (`POST /detect-language` en whisper) y campo opcional
  `language` en `POST /v1/documents/upload` (y `--language` en `tools/client`). Un
  código desconocido devuelve `400 invalid_language`.
- Servicio `qwen-asr` (Qwen3-ASR-1.7B + Qwen3-ForcedAligner-0.6B) para el chino
  (`zh`, `yue`), solo con `docker-compose.gpu.yml`. Descarga con
  `MODELS=qwen-asr make setup-models`.
- whisper en GPU con `docker-compose.gpu.yml` (imagen con `CUDA=true`, cuBLAS 12.8).
- Diarización de audio con `diarize=true`: servicios `nemotron` (Nemotron 3 Diarization,
  hasta 8 hablantes) y `pyannote` (community-1, con `num_speakers` mayor que 8), en CPU en
  el compose base y en GPU con `docker-compose.gpu.yml` (imágenes con `CUDA=true`). Si el
  diarizador no está desplegado o falla, falla el trabajo.
- Campo opcional `num_speakers` en `POST /v1/documents/upload` (y `--num-speakers` en
  `tools/client`). Sin `diarize=true` o si no es un entero ≥ 1, `400 invalid_num_speakers`.
- JSON de audio: `metadata_audio` con `asr_model`, `diarization_model` y `speakers`
  (`id`, `speech_seconds`, `turns`); `audio_segments` con `start_offset`, `end_offset` y
  `speaker`; chunks de audio con `start`, `end` y `speakers`.
- `POST /transcribe` (whisper y qwen-asr) acepta `word_timestamps`, y los servicios de
  audio devuelven el modelo usado (`model`).
- `make setup-models` descarga `nemotron` y `pyannote` (este exige `HF_TOKEN`); `doctor`
  avisa si faltan.

### Changed
- whisper pasa de `large-v2` a `large-v3-turbo`
  (`dropbox-dash/faster-whisper-large-v3-turbo`): hay que descargarlo con
  `MODELS=whisper make setup-models` + `make models-sync`. Con un staging anterior,
  `WHISPER_MODEL=large-v2` mantiene el modelo antiguo.
- El audio-worker elige el motor según el idioma y ya no envía `diarize` a whisper.
  `whisper` y `audio-worker` deben desplegarse a la vez.
- `ctranslate2==4.9.0` fijado en whisper.
- `download_models.py` admite revisión fijada y descarga directa a `models/<dir>/`
  (Qwen), y calcula el sha256 del manifiesto por bloques.
- El hablante ya no se escribe dentro del texto del chunk de audio (`[hablante]: `): va en
  un campo aparte y los chunks juntan segmentos de varios hablantes.
- `audio_segments` se guarda en el almacén de artefactos (en Redis queda la referencia
  `sha256:`) y el GC lo recorre. `completion-worker` y `audio-worker` deben desplegarse a la vez.

### Fixed
- Offsets de los chunks de audio: eran índices de segmento y ahora son posiciones
  de carácter. Las entidades de los chunks posteriores al primero salían desplazadas.
- `AUDIO_CHUNK_MAX_CHARS` se ignoraba.
- El chunker de audio cuenta los espacios entre segmentos: ya no crea chunks
  sobrantes partidos a media palabra.
- El cliente de audio no reintenta un `ReadTimeout`: whisper seguía transcribiendo
  y cada reintento repetía el trabajo.
- whisper responde a `GET /health` mientras transcribe (antes no atendía nada y el
  healthcheck de Docker fallaba con audios largos); sigue atendiendo las
  transcripciones de una en una.
- `make package` guarda también las imágenes del overlay de GPU con el que arranca
  `install.sh`: faltaban `qwen-asr`, `vllm-minicpm` y docling con CUDA.
- `docs/API.md` sincronizada con el código: nombres de evento SSE, campos inexistentes
  (`results_url`, `error_detail`, `detail`), estados de job, tipos de fichero aceptados,
  `DELETE /v1/documents/{id}` que no estaba documentado, tabla de errores y nombres de
  métricas Prometheus (`ia_text_`).

### Added
- API key authentication middleware para orchestrator (`X-API-Key` header)
- `docker-compose.gpu.yml` override file para GPU opcional
- CONTRIBUTING.md para contribuciones públicas

### Changed
- `docker-compose.yml` default a CPU (sin `runtime: nvidia`)
- CI actualizado: `actions/upload-artifact` v3→v4, service containers para Redis/RabbitMQ

### Fixed
- CI roto por `actions/upload-artifact@v3` deprecated
- Bare `except:` en tests e2e y docling-server
- URL incorrecta en README (repositorio público de textFlow)

## [0.1.0] - 2026-07-20

### Added
- Event-driven microservices architecture: Go orchestrator + Python workers
- Workers: extraction (Docling), embeddings (bge-m3), entities (GLiNER), metadata, inference (vLLM), completion, audio (Whisper), image (multimodal LLM)
- RabbitMQ broker con thread-safe channel pool y publisher confirms
- Redis client con TTL propagation y reconnection
- REST API con upload, polling, SSE streaming, batch processing
- SSRF protection, rate limiting, circuit breaker middleware
- Prometheus metrics: jobs_total, job_duration_seconds, queue_depth, http_requests
- Health checks para Redis y RabbitMQ
- Air-gapped deployment: 100% offline tras descarga inicial de modelos
- Docker Compose con healthchecks para todos los servicios
- BaseWorker/BaseAsyncWorker/BasePubSubWorker unificación para Python workers
- Adaptive Flow Control: admission control, RabbitMQ queue limits, AIMD semaphore
- Inference cache (Redis) para evitar llamadas redundantes al LLM
- Race condition fixes en inference assembly y pubsub reliability

### Security
- Non-root Dockerfiles para todos los servicios
- Credenciales RabbitMQ con placeholders `CHANGE_ME_*` + validación
- CORS configurable via `CORS_ORIGINS_LIST`
- `deploy/docker/.env` des-trackeado de git

## Guía de versiones

- **MAJOR:** cambios incompatibles en la API
- **MINOR:** nueva funcionalidad backward-compatible
- **PATCH:** bug fixes backward-compatible
