# textFlow

**Event-driven microservices platform for intelligent document processing.**

textFlow extrae, analiza y enriquece contenido de documentos, imágenes y archivos de audio usando orquestación en Go y workers Python con modelos ML. Diseñado para despliegue **air-gapped** (sin acceso a internet).

---

## 🚀 Quick Start

Requisitos: **docker + compose v2** y un **backend ML que tú proves** (embeddings + LLM para inferences; p.ej. Ollama/OpenAI-compat/vLLM). Los modelos de fichero local (GLiNER, whisper, docling, Nemotron, pyannote y, con GPU, Qwen3-ASR) los baja el repo.

```bash
# 1. Configura tus backends (embeddings + LLM de inferencia)
cp .env.example .env          # .env ÚNICO, en la raíz
$EDITOR .env                  # bloque BACKENDS: EMBEDDINGS_* / INFERENCE_*

# 2. Descarga los modelos que elijas (interactivo; endpoint-resolved se excluye)
make setup-models             # o: MODELS="gliner docling whisper" make setup-models

# 3. Levanta TODO y valida: doctor → modelos → sync → build → up → smoke E2E
make bootstrap

# Saltos parciales: SKIP_BUILD=1 SKIP_MODELS=1 make bootstrap
# Solo validación: make doctor && make smoke-test
```

Si `make doctor` falla, te dice exactamente qué arreglar (`.env`, modelos que faltan, URL con `/v1` de más...). MiniCPM/vision y el modelo de embeddings son endpoint-resolved: NO se descargan aquí.

> **GPU (dev, opcional):** la base compose es CPU-only. En un host con NVIDIA añade el overlay para Docling/workers en CUDA:
> `docker compose -f deploy/docker/docker-compose.yml -f deploy/docker/docker-compose.gpu.yml up -d` — ver [`docs/GPU.md`](docs/GPU.md).

---

## 📋 Arquitectura

```
                                    ┌─────────────────────┐
                                    │     RabbitMQ         │
Document ──▶ [Orchestrator] ───────▶ │  extract_text queue  │
           (Go/Gin, port 8080)      └──────────┬──────────┘
                                    ┌──────────┴──────────┐
                                    ▼                     ▼
                         ┌──────────────────┐  ┌─────────────────┐
                         │  extraction-worker │  │  audio-worker   │
                         │  (Docling)         │  │  (Whisper)      │
                         └────────┬─────────┘  └─────────────────┘
                                  │ texto extraído
                    ┌─────────────┼─────────────┐
                    ▼             ▼             ▼
           ┌────────────┐ ┌───────────┐ ┌──────────┐
           │ embeddings │ │  entities │ │ metadata │
           │  -worker   │ │  -worker  │ │  -worker  │
           │ backend    │ │  GLiNER   │ │           │
           └────────────┘ └───────────┘ └───────────┘
                    │             │             │
                    └─────────────┼─────────────┘
                                  ▼
                         ┌──────────────────┐
                         │ completion-worker│
                         │ (agregador)      │
                         └────────┬─────────┘
                                  ▼
                              [Redis]
                                  │
                              resultados
```

### Servicios

| Servicio | Lenguaje | Puerto | Propósito | GPU |
|----------|----------|--------|-----------|-----|
| `orchestrator` | Go/Gin | 8080 | REST API, orquestación, SSRF validation | No |
| `resource-manager` | Go | 9090 | Monitoreo de memoria GPU | No |
| `extraction-worker` | Python | — | Extracción Docling (PDF, DOCX, PPTX) | Opcional |
| `embeddings-worker` | Python | — | Cliente de embeddings del backend que proveas (`EMBEDDINGS_BASE_URL`) | No |
| `entities-worker` | Python | — | NER con GLiNER + Regex patterns | Opcional |
| `metadata-worker` | Python | — | Analytics de texto | No |
| `inference-worker` | Python | — | Micro-inferencias con vLLM | Sí |
| `completion-worker` | Python | — | Agregación de resultados, webhooks | No |
| `audio-worker` | Python | — | Detección de idioma, transcripción (Whisper; Qwen3-ASR para chino con GPU) y diarización (Nemotron; pyannote con más de 8 hablantes) | Opcional |
| `image-worker` | Python | — | Análisis multimodal LLM | Sí |
| `regex-entity-extractor` | Go | 8081 | Extracción PII (email, teléfono, IBAN...) | No |

### Infraestructura

| Servicio | Imagen | Puertos | Propósito |
|----------|--------|---------|-----------|
| RabbitMQ | rabbitmq:3.13 | 5672, 15692 | Message broker |
| Redis | redis:7-alpine | 6379 | Estado (TTL 24h) |
| Docling | quay.io/docling-project/docling-serve | 5001 | Extracción de documentos |
| Redis Exporter | oliver006/redis_exporter | 9121 | Métricas Prometheus |

---

## ✨ Características

- **Procesamiento multimodal:** Documentos (PDF, DOCX, PPTX), imágenes, audio, spreadsheets
- **Embeddings agnósticos:** el backend que tú proveas vía `EMBEDDINGS_BASE_URL` (dims vía `EMBEDDINGS_DIMENSION`)
- **Reconocimiento de entidades:** GLiNER (PERSON, ORGANIZATION, LOCATION, MONEY) + 20+ patterns regex (EMAIL, PHONE, IBAN, DNI, etc.)
- **Transcripción de audio:** detección de idioma (o `language` en la petición) y Whisper large-v3-turbo con VAD; con GPU, el chino va a Qwen3-ASR
- **Diarización de audio:** con `diarize=true`, cada segmento y chunk lleva sus hablantes (`int1`, `int2`…) y la salida incluye tiempo de habla y turnos por hablante; Nemotron 3 hasta 8 hablantes y pyannote con `num_speakers` > 8
- **Análisis de imágenes:** LLM multimodal para extracción del texto visible
- **API REST:** Upload, polling con SSE streaming, batch processing
- **Webhook notifications:** Notificaciones al completar
- **Air-gapped:** 100% offline tras descarga inicial de modelos
- **Métricas Prometheus:** jobs_total, job_duration_seconds, queue depths

---

## 📂 Estructura del Proyecto

```
textflow/
├── cmd/                          # Servicios
│   ├── orchestrator/             # API REST Go (puerto 8080)
│   ├── resource-manager/         # Monitoreo GPU Go (puerto 9090)
│   ├── extraction-worker/        # Python - Docling
│   ├── embeddings-worker/        # Python - cliente backend embeddings
│   ├── entities-worker/          # Python - GLiNER NER
│   ├── metadata-worker/          # Python - Analytics
│   ├── inference-worker/         # Python - vLLM (opcional)
│   ├── completion-worker/        # Python - Agregador
│   ├── audio-worker/             # Python - Whisper
│   ├── image-worker/             # Python - Multimodal LLM
│   └── regex-entity-extractor/   # Go - PII patterns
├── internal/                      # Paquetes Go compartidos
│   ├── broker/                   # Cliente RabbitMQ
│   ├── config/                   # Configuración
│   ├── events/                   # Event bus (Redis Pub/Sub)
│   ├── health/                   # Health checking
│   ├── middleware/              # Rate limiting, circuit breaker
│   ├── models/                  # Modelos de datos
│   └── redis/                   # Cliente Redis
├── pkg/                          # Paquetes compartidos
│   ├── logging/                  # Logging estructurado Go
│   ├── metrics/                  # Prometheus metrics Go
│   └── worker_common/           # BaseWorker Python
├── deploy/
│   ├── docker/                   # Docker Compose
│   │   ├── docker-compose.yml    # Servicios completos
│   │   └── docker-compose.gpu.yml # Con GPU
│   └── package/                  # Scripts air-gapped
├── docs/                         # Documentación
│   ├── API.md                    # Referencia completa de la API
│   ├── AIRGAPPED_DEPLOYMENT.md  # Guía deployment offline
│   └── swagger/                  # OpenAPI specs
├── tools/
│   └── client/                   # CLI client en Go
├── models/                       # Staging de modelos locales (~12 GB, gitignored)
├── bin/                          # Binarios compilados (gitignored)
├── Makefile                      # Comandos de build
└── README.md                     # Este archivo
```

---

## 🔧 Uso de la API

### Subir y procesar un documento

```bash
curl -X POST http://localhost:8080/v1/documents/upload \
  -F "file=@documento.pdf" \
  -F "features=inferences"
```

### Verificar estado del job

```bash
curl http://localhost:8080/v1/documents/{job_id}
# Respuesta: {"job_id":"abc-123","status":"completed","current_step":"metadata"}
```

### Descargar resultados

```bash
curl http://localhost:8080/v1/documents/{job_id}/download | gunzip > resultados.json
```

### Streaming con SSE

```bash
curl -N http://localhost:8080/v1/jobs/{job_id}/stream
```

### Batch processing

```bash
curl -X POST http://localhost:8080/v1/documents/batch \
  -H "Content-Type: application/json" \
  -d '{"documents":[{"text":"..."},{"text":"..."}]}'
```

### Endpoints principales

| Método | Endpoint | Descripción |
|--------|----------|-------------|
| `GET` | `/health` | Health check con estado de Redis/RabbitMQ |
| `POST` | `/v1/documents/process` | Crear job (base64 o URL) |
| `POST` | `/v1/documents/upload` | Subir archivo (multipart/form-data) |
| `GET` | `/v1/documents/{job_id}` | Estado del job (polling) |
| `GET` | `/v1/documents/{job_id}/download` | Descargar resultados (gzip JSON) |
| `DELETE` | `/v1/documents/{job_id}` | Eliminar job |
| `GET` | `/v1/jobs/{job_id}/stream` | Eventos SSE |
| `POST` | `/v1/documents/batch` | Batch de documentos |
| `GET` | `/v1/batches/{batch_id}/status` | Estado del batch |
| `GET` | `/metrics` | Métricas Prometheus |

---

## 🛠️ Desarrollo

### Comandos Makefile

```bash
make help                  # Mostrar todos los comandos

# Ejecutar localmente (requiere infra primero)
make run-orchestrator       # Orchestrator en puerto 8080
make run-resource           # Resource manager en puerto 9090
make run-embeddings-worker  # Worker de embeddings
make run-entities-worker    # Worker de entidades
make run-audio-worker       # Worker de audio
make run-image-worker       # Worker de imágenes
make run-workers            # Todos los workers

# Infraestructura
make infra-up              # Iniciar RabbitMQ, Redis, Docling
make infra-down            # Detener infraestructura

# Docker
make docker-up              # Iniciar todos los servicios
make docker-down            # Detener todos
make docker-logs            # Ver logs de todos los servicios

# Testing
make test                   # Tests Go
make test-coverage          # Tests con coverage HTML
make test-python            # Tests Python (pytest)

# Calidad
make lint                   # Linter Go (golangci-lint)
make lint-fix               # Corregirissues del linter
make format                 # Formatear Go y Python

# Build
make build                  # Compilar todos los binarios → bin/
make build-orchestrator     # Solo orchestrator
make build-resource-manager # Solo resource-manager
make build-client          # Solo CLI client
```

### Tests unitarios

```bash
# Go
go test -v ./internal/redis/...
go test -v ./internal/broker/...

# Python
pytest cmd/embeddings-worker/tests/ -v
pytest cmd/entities-worker/tests/ -v
pytest cmd/*/tests -v
```

---

## 📦 Despliegue Air-Gapped

Diseñado para funcionar **sin acceso a internet** tras la descarga inicial de modelos.

### 1. Preparar bundle de deployment

```bash
make package   # ~43 GB bundle completo en dist/
```

### 2. Transferir al servidor objetivo

```bash
make deploy HOST=10.0.0.5   # Requiere rsync
```

### 3. Instalar en target

```bash
make install-remote HOST=10.0.0.5
```

### Modelos requeridos (staging ~12 GB esenciales)

```
models/
├── gliner-small-v2.1/         # NER (pesos ~583 MB + assets vendidos)
├── deberta-v3-small/          # Tokenizer backbone (~274 MB)
├── whisper/                   # Audio faster-whisper-large-v3-turbo (~1.6 GB)
├── qwen3-asr-1.7b/            # Audio en chino con GPU (~4.7 GB)
├── qwen3-forcedaligner-0.6b/  # Alineador de Qwen3-ASR (~1.8 GB)
├── nemotron-3-diarization/    # Diarización (~400 MB)
├── pyannote-community-1/      # Diarización de más de 8 hablantes (~33 MB)
├── docling/                   # Artefactos Docling (~900 MB)
├── huggingface_cache/         # hub cache HF (CAS compartido)
└── MANIFEST.txt               # ruta+sha256 relativas
```

---

## 📊 Monitoreo

### Health endpoint

```bash
curl http://localhost:8080/health
# {
#   "status": "up",
#   "components": {
#     "redis": "up",
#     "rabbitmq": "up"
#   }
# }
```

### Métricas Prometheus

```bash
curl http://localhost:8080/metrics
```

Métricas disponibles:

- `ia_text_jobs_total{status,type}` — Jobs totales por estado
- `ia_text_job_duration_seconds` — Histograma de duración
- `ia_text_jobs_in_progress` — Jobs procesando actualmente
- `ia_text_queue_depth` — Profundidad de colas RabbitMQ
- `ia_text_http_requests_total{method,path,status}` — Requests HTTP

El prefijo `ia_text_` se conserva por compatibilidad con dashboards y alertas
existentes.

---

## 🔒 Seguridad

- **Air-gapped:** Sin acceso a internet en producción
- **SSRF protection:** Validación de URLs, bloquea metadata clouds
- **Validación de archivos:** Whitelist de extensiones, límites de tamaño
- **Rate limiting:** 100 req/s por IP (middleware global) + admission control configurable (`INGESTION_RATE_LIMIT`, 10 req/s por defecto)
- **Circuit breaker:** Protección contra fallos en cascada
- **Usuarios no-root:** Containers corren como usuario no privilegiado

---

## 🧪 Testing Offline (Entities Worker)

```bash
# Diagnosticar problemas de modo offline
python cmd/entities-worker/offline_diagnosis.py

# Test de extracción sin red
docker run --network=none textflow-entities-worker python worker.py

# Verificación de modelos
ls -la models/gliner-small-v2.1/
# Debe incluir: config.json, pytorch_model.bin, spm.model, tokenizer_config.json
```

---

## 📚 Documentación Adicional

| Archivo | Descripción |
|---------|-------------|
| `docs/API.md` | Referencia completa de la API REST |
| `docs/deployment-guide.md` | Guía de despliegue air-gapped y verificación |
| `docs/MODELS.md` | Inventario canónico de modelos (fuente de verdad) |
| `docs/GPU.md` | GPU, Docling CUDA, Whisper, Qwen3-ASR y diarización, reparto de memoria, benchmarks |
| `docs/ARCHITECTURE.md` | Pipeline, artefactos, profiles, stages |
| `docs/CONFIGURATION.md` | Referencia env + compose |
| `docs/PERFORMANCE.md` | Cómo reproducir benchmarks |
| `docs/TROUBLESHOOTING.md` | Docker/GPU/modelos/Docling/colas/LLM |
| `docs/OPERATIONS.md` | Upgrades, rollback, GC, monitoreo |
| `docs/SECURITY.md` | SSRF, webhooks, red interna, secrets |
| `docs/COMPATIBILITY.md` | Matriz versiones / CUDA / driver |
| `docs/roadmap.md` | Alcance público y limitaciones conocidas |
| `cmd/entities-worker/README.md` | Documentación del worker de entidades |
| `AGENTS.md` | Convenciones de código y arquitectura |

---

## 📄 Licencia

Apache-2.0. Ver [`LICENSE`](LICENSE).
