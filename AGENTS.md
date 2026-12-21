# AGENTS.md - textFlow

**Idioma**: Responde siempre en español.

Event-driven microservices: Go orchestrator + Python workers (RabbitMQ, Redis, Docling).

---

## Communication Style

**Skill:** `token-efficient-communication`

- **Compression Level:** Moderate (eliminate fluff, preserve critical context)
- **Exception Zones:** Architecture documentation (README.md, AGENTS.md), complex debugging, developer onboarding
- **Focus:** Actionable, structured responses with minimal preamble

See `~/.config/opencode/skills/token-efficient-communication/` for full details and examples.

---

## Build / Test Commands

```bash
make help                  # Show all commands
make infra-up              # Start RabbitMQ, Redis, Docling
make infra-down            # Stop infrastructure
make docker-up/down        # Start/stop all with docker-compose
make run-orchestrator      # Run orchestrator (port 8080)
make run-embeddings-worker # Run embeddings worker
make run-entities-worker   # Run entities worker ⚠️ offline-critical
make run-workers           # All workers
make test                  # Run all Go tests
make test-coverage         # With coverage HTML
make test-python           # Run all Python tests
make lint / lint-fix       # golangci-lint
make format                # go fmt + black + isort
make build                 # Build all binaries → bin/
make build-orchestrator    # Build orchestrator only → bin/orchestrator
make build-resource-manager # Build resource-manager → bin/resource-manager
make build-client          # Build tools/client → bin/client
```

### Single Tests

**Go:** `go test -v ./internal/redis/...` | `-run TestFunc` | `./internal/redis/client_test.go`

**Python:** 
- `pytest cmd/embeddings-worker/tests/test_chunking.py -v`
- `pytest cmd/embeddings-worker/tests/test_chunking.py::TestChunkingService::test_basic_chunking -v`
- `pytest cmd/entities-worker/tests/test_api.py -v`

**Entities Worker Offline:**
```bash
python cmd/entities-worker/offline_diagnosis.py
python cmd/entities-worker/test_offline_ner.py
docker run --network=none entities-worker python test_offline_ner.py
```

---

## Code Style

### Imports (3 sections, alphabetical)
```python
# Standard library
import logging, os
from typing import Dict, List, Optional

# Third-party
import pika, redis
from fastapi import FastAPI
from pydantic import BaseModel, Field

# Local
from pkg.worker_common.base import BaseWorker
```

### Naming

| Element | Convention | Example |
|---------|------------|---------|
| Python classes | PascalCase | `EmbeddingService` |
| functions/vars | snake_case | `generate_embeddings` |
| constants | UPPER_SNAKE | `MAX_RETRIES` |
| private | underscore | `_redis_client` |
| Go exported | PascalCase | `RedisClient` |
| Go unexported | camelCase | `jobTTL` |

### Error Handling

**Python:**
```python
try:
    result = process(data)
except ValueError as e:
    logger.warning(f"Validation error: {e}")
    raise HTTPException(status_code=400, detail=str(e))
except Exception as e:
    logger.error(f"Processing failed: {e}")
    raise HTTPException(status_code=500, detail="Processing error")
```

**Go:**
```go
result, err := client.GetJobStatus(ctx, jobID)
if err != nil {
    logger.Error().Err(err).Str("job_id", jobID).Msg("Failed to get status")
    return fmt.Errorf("job not found: %w", err)
}
```

### Config

**Python:** `pydantic_settings.BaseSettings` with `env_prefix`
**Go:** struct with `env:"VAR_NAME,required"` or `default:"value"` tags

---

## Project Structure

```
cmd/              # Orchestrator (Go, 8080), resource-manager (Go, 9090),
                  # embeddings-worker, entities-worker, extraction-worker,
                  # metadata-worker, completion-worker (Python)
internal/         # Go: broker/, config/, events/, middleware/, models/, redis/
pkg/              # shared: logging/, metrics/, events_python.py, worker_common/base.py
```

---

## Architecture

| Service | Lang | Port | Notes |
|---------|------|------|-------|
| orchestrator | Go/Gin | 8080 | REST API, SSRF validation |
| resource-manager | Go | 9090 | GPU monitoring |
| embeddings-worker | Python | - | cliente remoto `/v1/embeddings` (`EMBEDDINGS_*`), sin modelo local |
| entities-worker | Python | - | GLiNER ⚠️ offline |
| extraction-worker | Python | - | Docling (extracción de documentos) |

**Redis keys:** control/raw: `orchestrator:job:{id}:{status|steps|features|error|entities|metadata|entities_raw}` + refs `sha256:<hex>` para `:text|:chunks|:embeddings|:inference_embeddings|:audio_segments` (blobs en FS artifact store); resultados en `results-data/{jobID}.json`.

### DAG del pipeline (IMPORTANTE)

El DAG **no** vive en el orchestrator Go. Vive en `configs/pipeline.json`
(`PipelineDefinition`): routing fan-out en `cmd/extraction-worker/worker.py`
(vía `PipelineDefinition.queues_for`) y `required_steps` en
`cmd/completion-worker/completion_worker.py` (vía `PipelineDefinition.steps_for`).
`internal/pipeline/` fue eliminado (dead code, 0 callers).

### Metadata del pipeline

extraction-worker calcula SIEMPRE metadata fast (`filename`, `file_size_bytes`,
`sha256`, `mime_type` vía libmagic) y después enriquece vía exiftool (author,
title, page_count, exif_data, ...) en TODOS los jobs. El enriquecimiento corre
en un thread (`asyncio.to_thread`) para no bloquear el event loop async, con
timeout anti-cuelgue `EXIFTOOL_TIMEOUT` (default 10s; exiftool típico = ms).
El feature `metadata_deep` fue ELIMINADO de la whitelist del orchestrator
(batch.go/main.go): si un cliente lo envía se ignora con warn (feature
inválido), sin pérdida funcional. Split en `cmd/extraction-worker/worker.py`:
`extract_metadata_fast()` / `extract_metadata_deep()`.

### Migración big-bang del DAG (D4)

El DAG declarativo vive en `configs/pipeline.json` (`PipelineDefinition`,
cargado por `pkg/worker_common/pipeline_config.py`). `pipeline_version` en
`JobMessage` (escape hatch): los workers lo leen pero lo ignoran si vale "v1".

Runbook de migración (big-bang con drain, NO dual-run):
1. Stop admission: no aceptar nuevos `POST /v1/documents` (pausar llamadas / LB).
2. Drain: esperar `ZCard active_jobs == 0` (jobs en vuelo completan; `JobTimeout=60m`
   acota el peor caso). Caveat: `ExpireStuckJobs` solo expira job-level
   `pending`/`processing`/`extracting`.
3. Deploy: subir imágenes nuevas (orchestrator con `pipeline_version`, workers con
   `configs/pipeline.json`).
4. Resume admission y verificar `GET /v1/documents/:id` con un job de prueba
   (spreadsheet + full + features=["inferences"]).

### Entities-worker: regex en thread paralelo (D2)

`entities_worker.py:extract_regex_parallel()` ejecuta la extracción regex
(microservicio Go vía HTTP, I/O-bound) en un `ThreadPoolExecutor(max_workers=1)`
concurrente a GLiNER (CPU/GPU-bound). El `:text` se fetcha antes del dispatch.
Degrade silencioso: si el servicio regex falla, se retorna solo GLiNER. Control:
`REGEX_ENABLED` (default true), `REGEX_SERVICE_URL`, `REGEX_TIMEOUT` (vía
`app/config/settings.py`).

### Artifact store FS (D3)

Blobs grandes salen de Redis (`maxmemory 1gb + noeviction`) hacia FS local con
hash sharding en `pkg/worker_common/artifact_store.py` (`FSStore`, path
`data/{ab}/{cd}/{sha256}.bin`, 65k buckets, escritura atómica). Keys migradas:
`:text`, `:chunks`, `:embeddings`, `:inference_embeddings`, `:audio_segments`, `:results`. En Redis
quedan solo refs `sha256:<hex>` + control/locks + `:micro_inferences_raw`.
Compat: un valor que NO empieza con `sha256:` se interpreta como payload legacy
(raw) — lectores usan `resolve()`/`resolve_text()`. Sin TTL en FS: limpieza vía GC
de reachability `pkg/worker_common/artifact_gc.py` (`python -m
pkg.worker_common.artifact_gc --dry-run --min-age 24h`, métrica
`artifact_gc_bytes_reclaimed`; ver OPERATIONS.md). Volumen `artifacts-data`
montado en `/app/data/artifacts`.

### Inference-worker: AdaptiveSemaphore (integrado tras `INFERENCE_ADAPTIVE_ENABLED`)

`cmd/inference-worker/adaptive_semaphore.py` (AIMD congestion control, thread-safe,
con tests unitarios) YA está integrado en `cmd/inference-worker/inference_worker.py`,
pero detrás del flag `INFERENCE_ADAPTIVE_ENABLED` (default `false`): con `false` el
comportamiento es idéntico al anterior. Con `true` se activa:
- `_call_llm()` (helper que sustituye el `requests.post` en `extract_inferences` y en
  `extract_inferences_batch`) adquiere un token del semáforo antes de la llamada LLM y lo
  libera con `is_error` al terminar. La señal de congestión es **binaria** (TCP Reno):
  éxito → cwnd +1 (ACK); error/timeout → cwnd // 2. `LLM_TIMEOUT` actúa como el RTO de
  TCP. NO se mide tokens/s como señal de control (la API OpenAI mezcla prompt processing
  + generation, haciendo la métrica ambigua y dependiente del backend). Si `acquire`
  falla (cooldown/saturación), devuelve resultado vacío (degradación silenciosa).
- Prefetch dinámico: `ADAPTIVE_MAX_CONCURRENCY + BATCH_SIZE` (batch) o
  `ADAPTIVE_MAX_CONCURRENCY` (sin batch), salvo `PREFETCH_COUNT` explícito.
- Métricas Prometheus: `inference_worker_cwnd`, `inference_worker_in_flight`,
  `inference_worker_cooldown`, `inference_worker_llm_requests_total`,
  `inference_worker_llm_timeouts_total` (gauges en vivo por-llamada vía
  `_export_adaptive_metrics()`), y `inference_worker_llm_tokens_per_sec` (solo
  observabilidad — no es señal de control).
- Graceful shutdown en `cleanup()`: espera `in_flight == 0` (timeout `LLM_TIMEOUT+30`).

El worker sigue siendo pika `BlockingConnection` single-threaded: el semáforo gatea la
llamada LLM pero NO hay `ThreadPoolExecutor` tocando pika. El `ThreadPoolExecutor`
(reservado como `self._executor`, sin uso) y el rediseño completo del loop pika (acks vía
`add_callback_threadsafe`) quedan para los benchmarks de la Fase 2 (W6), cuando haya GPU +
modelos (bge-m3, deberta, gliner) + vLLM + infra arriba, para medir antes/después. Ver
`cmd/inference-worker/adaptive_semaphore.py` y `docs/ARCHITECTURE.md`.

---

## Air-Gapped Deployment (CRITICAL)

**No internet at build or runtime.**

### Model Files

Los modelos se cargan desde el volumen Docker compartido `models-data`, poblado desde
el staging `models/` con `make models-sync`. Staging con `make setup-models`
(interactivo o `MODELS="gliner whisper docling"`; el catálogo solo tiene modelos
de fichero local — embeddings/LLM/vision **se resuelven por endpoint**, vía env
vars del bloque BACKENDS de `.env`). `make doctor` valida env + staging +
backends (fail-fast); `make bootstrap` encadena doctor → setup-models →
models-sync → build → up → doctor → smoke.

- Archivos pequeños de modelos (tokenizer/config de GLiNER, `special_tokens_map.json`
  de deberta) están **vendorizados** en `deploy/models-assets/` (SHA256SUMS): los
  repos upstream los perdieron en 2026. huggingface_hub 2.x usa **CAS compartido**
  (`hub/blobs/<shard>/`): copiar dirs sueltos rompe symlinks; `seed_whisper` trae
  los shards colgados.
- `models-data:/models:ro` → `entities-worker` (`HF_HOME=/models/huggingface_cache`,
  GLiNER + DeBERTa), `whisper` (`MODEL_PATH=/models/whisper`), `docling`
  (`DOCLING_SERVE_ARTIFACTS_PATH=/models/docling`), y en el GPU overlay
  `qwen-asr` (`ASR_MODEL_PATH`, `ALIGNER_MODEL_PATH`), `nemotron` y `pyannote`
  (`MODEL_PATH`) y `vllm-minicpm`.
- Layout dentro del volumen: `deberta-v3-small/`, `gliner-small-v2.1/`,
  `whisper/`, `docling/`, `huggingface_cache/`, y opcionales con GPU
  `qwen3-asr-1.7b/`, `qwen3-forcedaligner-0.6b/`, `nemotron-3-diarization/`,
  `pyannote-community-1/` y `minicpm-v-4.5/`. pyannote tiene acceso restringido en
  Hugging Face: se descarga con `HF_TOKEN` en el entorno.
- Los workers que hablan con backends en el HOST (embeddings, completion,
  inference, image-analyzer) requieren la red `docker_default` + `extra_hosts:
  host.docker.internal:host-gateway` — `backend`/`datastore` son `internal: true`.
- `.env` ÚNICO en la raíz: el Makefile inyecta `--env-file .env` a compose.
  Las BASE_URL de backends van SIN sufijo `/v1` (los clientes lo añaden:
  `/v1/v1/embeddings` = fallo silencioso).

### Docker Build Rules

- ✅ `pip install`, `go get`
- ❌ `RUN python download_*.py`, `wget`, HF Hub API
- ✅ `ENV HF_HUB_OFFLINE=1` + `ENV TRANSFORMERS_OFFLINE=1`
- ✅ `local_files_only=True` when loading models

### Verification

```bash
docker run --network=none entities-worker
```

---

## Go Binary Convention

Todos los binarios Go se buildean en `bin/` en la raíz del proyecto. Nunca en el directorio del source.

### Regla única

```bash
go build -o bin/<nombre> <package>   # correcto
go build -o cmd/foo/foo ./cmd/foo    # INCORRECTO — nunca en el source
```

### Binarios del proyecto

| Target Makefile | Salida |
|-----------------|--------|
| `make build-orchestrator` | `bin/orchestrator` |
| `make build-resource-manager` | `bin/resource-manager` |
| `make build-client` | `bin/client` |
| `make build` | todos los anteriores |

`bin/*` y `tools/client/client` están en `.gitignore` — **nunca commitear binarios compilados**.

### Si un binario acaba trackeado en git por error

```bash
git rm --cached <ruta-del-binario>
# Añadir la ruta a .gitignore si no está ya cubierta
```

---

## Stack Multimodal (audio + imagen)

Routing por extensión en el orchestrator (`cmd/orchestrator/main.go`): `.mp3/.wav/.m4a/.ogg` → `audio`, `.jpg/.jpeg/.png` → `image`. Los workers (`cmd/audio-worker/`, `cmd/image-worker/`) usan el patrón async `BaseAsyncWorker` y NO cargan modelos locales — son clientes HTTP de servicios externos.

| Worker | Servicio externo | Endpoint |
|--------|------------------|----------|
| `audio-worker` | `whisper` (deploy/docker/whisper) | `POST /detect-language` (multipart `audio`) + `POST /transcribe` (multipart `audio`+`language`+`word_timestamps`) |
| `audio-worker` | `qwen-asr` (deploy/docker/qwen-asr, solo GPU overlay) | `POST /transcribe` (mismo contrato que whisper) para `zh`/`yue` |
| `audio-worker` | `nemotron` (deploy/docker/nemotron; CPU, o GPU con el overlay) | `POST /diarize` (multipart `audio`) con `diarize=true` |
| `audio-worker` | `pyannote` (deploy/docker/pyannote; CPU, o GPU con el overlay) | `POST /diarize` (multipart `audio`+`num_speakers`) con `num_speakers` > 8 |
| `image-worker` | `image-analyzer` (deploy/docker/image-analyzer) | `POST /analyze` (OCR) + `POST /describe` (`full` only) |

**image-analyzer** (micro-servicio propio, `deploy/docker/image-analyzer/app/main.py`): FastAPI con dos capacidades separadas: `POST /analyze` (OCR del texto visible) y `POST /describe` (descripción semántica, solo para `profile=full`). Hace resize con Pillow (spec 5.1, `MAX_IMAGE_DIM`) y cachea por SHA256 en Redis (clave `image:{hash}` / `image:describe:{hash}`, TTL `CACHE_TTL_SECONDS`). Los backends LLM son **OpenAI-compatible** (`/v1/chat/completions`): `OCR_BASE_URL`/`OCR_MODEL` para OCR y `IMAGE_BASE_URL`/`IMAGE_MODEL` para descripción (si están vacíos, usa el backend OCR). Requiere la red `docker_default` para alcanzar `host.docker.internal` (las redes `internal: true` no tienen salida al host).

**whisper** (deploy/docker/whisper/app/main.py): FastAPI + faster-whisper (large-v3-turbo), con `vad_filter=True` (spec 5.2, VAD integrado). Modelo montado desde el volumen `models-data` (`MODEL_PATH=/models/whisper`, estructura HF cache). Con `word_timestamps=true` devuelve las palabras de cada segmento con sus tiempos (las usa la diarización). Todos los servicios de audio devuelven `model` (de ahí salen `asr_model` y `diarization_model`).

**Flujo de transcripción** (`cmd/audio-worker/transcription.py`): idioma de la petición (`language`) o detectado con `POST /detect-language`; `zh`/`yue` van a `qwen-asr` si existe `QWEN_URLS` (solo GPU overlay), el resto a whisper (ver `docs/API.md` §4c). `whisper` y `audio-worker` se despliegan juntos. Con `vllm-minicpm` al 85 % de la GPU, los servicios de audio no caben en una sola L40 (ver `docs/GPU.md`).

**Flujo de diarización** (`cmd/audio-worker/diarization.py` y `speakers.py`, ver `docs/API.md` §4b): solo con `diarize=true`. `nemotron` y `pyannote` están en el compose base (CPU, `DEVICE=cpu`); el overlay GPU los construye con `CUDA=true` (torch cu128 en vez de CPU) y fija `DEVICE=cuda`, como whisper. `DiarizationFlow.engine_for` elige Nemotron o, con `num_speakers` > 8, pyannote; si el que toca no está desplegado (`NEMOTRON_URLS`/`PYANNOTE_URLS`), el trabajo falla antes de transcribir. Transcripción (con palabras) y diarización van en paralelo y un fallo de cualquiera hace fallar el trabajo. `split_by_speaker` da cada palabra al turno que más la solapa (o al más cercano) y rehace los segmentos: corte donde cortó el motor, en cada cambio de hablante y en cada final de frase; hablantes `int1`, `int2`… por orden de aparición. El hablante va en un campo (`speaker` en `audio_segments`, `speakers` en los chunks), nunca en el texto: los chunks juntan segmentos de varios hablantes hasta `AUDIO_CHUNK_MAX_CHARS`. `metadata:audio` lleva `asr_model`, `has_diarization` y, con diarización, `diarization_model` y `speakers` (`id`, `speech_seconds`, `turns`). `audio_segments` (con `start_offset`/`end_offset` en `text`) va al almacén de artefactos.

### Regla `image_replaces_extraction` (completion-worker)

El completion-worker (`cmd/completion-worker/completion_worker.py`) y `PipelineDefinition.steps_for()` (`pkg/worker_common/pipeline_config.py`) reemplazan el step `extraction` por `image` o `audio` según el tipo de job (reglas `image_replaces_extraction` / `audio_replaces_extraction` en `configs/pipeline.json`). Si un job multimodal no finaliza (timeout), verifica que el step correcto (`image`/`audio`) esté completo.

---

## RabbitMQ Queue Declaration (CRITICAL)

Toda declaración de cola RabbitMQ debe incluir **exactamente los mismos argumentos** en Go y Python.

### Regla

Si modificas `internal/broker/rabbitmq.go:declareQueue()`, debes actualizar **todos** estos archivos en el mismo commit:

| Archivo | Función |
|---------|---------|
| `internal/broker/rabbitmq.go` | `declareQueue()` — Go orchestrator |
| `pkg/worker_common/queue_args.py` | `build_queue_arguments()` — helper compartido: TODO site Python construye su tabla aquí (fuente única de verdad, junto con `DLX_EXCHANGE`) |
| `pkg/worker_common/base.py` | `BaseWorker.run()` — embeddings, entities, metadata (usa `build_queue_arguments`) |
| `pkg/worker_common/async_base.py` | `BaseAsyncWorker.connect_rabbitmq()` — extraction, audio, image (usa `build_queue_arguments`) |
| `pkg/worker_common/rabbitmq.py` | `declare_queue()` — inference-worker, utilities (usa `build_queue_arguments`) |
| `pkg/worker_common/rabbitmq_async.py` | `declare_queue_async()` — extraction-worker (usa `build_queue_arguments`) |

Los tests que anclan la paridad Go↔Python viven en `pkg/worker_common/tests/test_queue_declaration_sites.py` (los 4 sites Python, con broker mockeado) y `pkg/worker_common/tests/test_queue_args.py` (helper).

### Args actuales

```python
# Tabla compartida: pkg/worker_common/queue_args.py:build_queue_arguments()
# (espejo exacto de internal/broker/rabbitmq.go:declareQueue())
arguments = {
    "x-dead-letter-exchange": "document_processor_dlx",
    "x-dead-letter-routing-key": f"{queue_name}_failed",
}
if QUEUE_MAX_LENGTH > 0:  # default 1000; 0 = sin límite (env QUEUE_MAX_LENGTH)
    arguments["x-max-length"] = QUEUE_MAX_LENGTH
    arguments["x-overflow"] = "reject-publish"
```

### Migración (colas ya existentes)

Los args de una cola NO se pueden cambiar in situ: RabbitMQ rechaza con `PRECONDITION_FAILED` cualquier re-declaración con args distintos. En despliegues con RabbitMQ persistente (mnesia/volumen), las colas ya existen con la tabla vieja (solo DLX) y el Go orchestrator ya declara con `x-max-length` — al desplegar la versión nueva, drain y borra/recrea las colas (o wipe del volumen de RabbitMQ) ANTES de arrancar, si no Go y Python fallan ambos con `PRECONDITION_FAILED` en loop. Con RabbitMQ efímero (dev, sin volumen) no hace falta nada.

### Síntomas de inconsistencia

- Workers entran en loop de reconexión con `PRECONDITION_FAILED`
- Los mensajes se acumulan en las colas (0 consumers)
- RabbitMQ logea: `inequivalent arg 'x-dead-letter-exchange'`
