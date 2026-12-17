# textFlow - API Reference

## Overview

textFlow is an event-driven microservices platform for document processing, featuring a REST API for job creation, status tracking, and result retrieval. The orchestrator coordinates extraction, embeddings, entity recognition, and metadata analysis through RabbitMQ and Redis.

**Base URL:** `http://localhost:8080`  
**API Version:** `v1`

> This document is the canonical API reference. The interactive spec served at
> `/swagger` (`docs/swagger/`) is generated from handler annotations and covers
> only the endpoints that currently carry them.

---

## Authentication

Authentication is disabled by default. When `API_KEY` is set in the
orchestrator environment, every request must include it in the `X-API-Key`
header; requests without a valid key receive `401 Unauthorized`. Enable it for
any deployment reachable outside a trusted network.

---

## Common Response Formats

### Success Response (200, 202)
```json
{
  "job_id": "job_abc123xyz",
  "status": "pending",
  "status_url": "http://localhost:8080/v1/documents/job_abc123xyz"
}
```

That is the shape returned by both creation endpoints (`202 Accepted`). `status` takes the
values listed in [Job Status Lifecycle](#4-get-job-status-polling); `status_url` is where to
poll.

### Error Response (4xx, 5xx)
```json
{
  "error": "error_code",
  "detail": "Human-readable error description"
}
```

---

## Endpoints

### 1. Health Check

**Endpoint:** `GET /health`

**Description:** Check if the orchestrator service is running and healthy.

**Response:** 
```json
{
  "status": "healthy",
  "timestamp": "2025-03-16T10:30:00Z",
  "service": "textflow",
  "version": "1.0.0",
  "uptime": "2h30m",
  "memory_usage": "Check /metrics for detailed memory metrics",
  "checks": {
    "redis": { "status": "healthy", "latency_ms": 1 },
    "rabbitmq": { "status": "healthy", "latency_ms": 3 }
  }
}
```

Status values: `healthy`, `degraded`, `down`. HTTP 200 for healthy/degraded, 503 for down.

**Example:**
```bash
curl http://localhost:8080/health
```

---

### 2. Create Job (Document Upload)

**Endpoint:** `POST /v1/documents/process`

**Description:** Create a new document processing job using base64-encoded document or URL. The orchestrator will extract text, generate embeddings, identify entities, and extract metadata.

**Request Body:**
```json
{
  "document_base64": "JVBERi0xLjQKJeLj...",  // Either this
  "document_url": "https://example.com/doc.pdf",  // Or this (if both are sent, base64 wins)
  "filename": "document.pdf",  // Optional
  "profile": "full",  // Optional: rag | full (default: full)
  "features": ["inferences"],  // Optional: enable extra pipeline stages
  "webhook_url": "https://myapp.com/webhook",  // Optional
  "webhook_secret": "my-secret"  // Optional
}
```

**Parameters:**
- `document_base64` (string, conditional): Base64-encoded document. Required if `document_url` is not provided.
- `document_url` (string, conditional): URL to the document. Required if `document_base64` is not provided. Must be a valid HTTP/HTTPS URL.
- `filename` (string, optional): Original filename for metadata tracking.
- `profile` (string, optional): Processing profile, `rag` or `full` (default `full`). See **§3b Processing Profiles**.
- `features` (array, optional): Extra pipeline stages to enable. Supported: `"inferences"` (requires vLLM/inference-worker), `"inference_embeddings"` (generates vector embeddings for inferences, requires `"inferences"`). Rich EXIF/XMP metadata (author, title, page count, etc.) is extracted for every job by default — no feature needed.
- `webhook_url` (string, optional): URL to notify when job completes.
- `webhook_secret` (string, optional): Secret for `X-Signature-256` HMAC verification.

**Response (202 Accepted):**
```json
{
  "job_id": "job_xyz789abc",
  "status": "pending",
  "status_url": "http://localhost:8080/v1/documents/job_xyz789abc"
}
```

**Error Examples:**
- `400 Bad Request`: Missing required fields or invalid JSON
- `400 Bad Request`: Invalid URL or SSRF attempt detected
- `400 Bad Request`: Document exceeds 10MB limit
- `500 Internal Server Error`: Failed to queue job

**Example:**
```bash
# Using base64
curl -X POST http://localhost:8080/v1/documents/process \
  -H "Content-Type: application/json" \
  -d '{
    "document_base64": "JVBERi0xLjQKJeLj...",
    "filename": "report.pdf"
  }'

# Using URL
curl -X POST http://localhost:8080/v1/documents/process \
  -H "Content-Type: application/json" \
  -d '{
    "document_url": "https://example.com/doc.pdf"
  }'
```

---

### 3. Upload File (Multipart)

**Endpoint:** `POST /v1/documents/upload`

**Description:** Upload a document, audio, image, or spreadsheet file directly as multipart form data. The orchestrator will process the file type automatically, extracting text and metadata, generating embeddings, identifying entities, and optionally running inferences.

**Supported File Types:**

| Category | Extensions | Max Size | Notes |
|----------|-----------|----------|-------|
| **Documents** | `.pdf`, `.txt`, `.doc`, `.docx`, `.ppt`, `.pptx` | 10 MB | Text extraction via Docling |
| **Spreadsheets** | `.xls`, `.xlsx`, `.csv`, `.json` | 5 MB | Flattened to text with max 2,000 rows |
| **Images** | `.jpg`, `.jpeg`, `.png` | 10 MB | Analysis via Multimodal LLM |
| **Audio** | `.mp3`, `.wav`, `.m4a`, `.ogg` | 500 MB | Language detection + transcription: Whisper, or Qwen3-ASR for Chinese on GPU. Optional speaker diarization (`diarize=true`) |

**Request:**
```
POST /v1/documents/upload HTTP/1.1
Content-Type: multipart/form-data; boundary=----Boundary

------Boundary
Content-Disposition: form-data; name="file"; filename="document.pdf"
Content-Type: application/pdf

[binary file content]
------Boundary
Content-Disposition: form-data; name="features"

inferences
------Boundary
Content-Disposition: form-data; name="diarize"

true
------Boundary
Content-Disposition: form-data; name="notify_webhook"

https://example.com/webhook
------Boundary--
```

**Parameters:**
- `file` (file, required): The file to upload. See **Supported File Types** table above.
- `profile` (string, optional): Processing profile, `rag` or `full` (default `full`). See **§3b Processing Profiles**.
- `features` (string, optional): Comma-separated list of extra pipeline features. Supported:
   - `inferences` — Generate micro-inferences from extracted text (requires vLLM).
   - `inference_embeddings` — Generate vector embeddings for inferences (requires `inferences`).
   - Rich EXIF/XMP document metadata (author, title, page count, etc. via exiftool) is extracted for every job by default, on top of the fast metadata (filename, size, hash, MIME type).
   - Only those two names are accepted. Anything else is dropped with a warning and an
     `invalid_features_total{reason="unknown_feature"}` metric; an empty or whitespace-only
     entry is ignored. There is no separate cap on how many features a request may list.
- `diarize` (boolean, optional): **Audio files only.** `true`, `1` or `yes` turns on speaker diarization: each segment and chunk of the transcript gets its speakers (`int1`, `int2`…). Needs the `nemotron` service (and `pyannote` for more than 8 speakers); if the diarizer is not deployed or fails, the job fails. Default: `false`. Ignored for non-audio files. See **§4b Speaker diarization**.
- `num_speakers` (integer, optional): **Audio files only, and only with `diarize=true`.** Expected number of speakers, a whole number of at least 1. Up to 8 it is ignored (Nemotron finds the speakers on its own); above 8 the audio is diarized with pyannote and that number. A value that is not a whole number ≥ 1, or any value without `diarize=true`, is rejected with `400 invalid_num_speakers` (validated for every upload, used only for audio).
- `language` (string, optional): **Audio files only.** Language code of the audio (`es`, `ru`, `zh`…), trimmed and lower-cased. It must be one of the 100 codes supported by faster-whisper, otherwise the upload is rejected with `400 invalid_language` (validated for every upload, used only for audio). When omitted, the audio-worker detects the language with whisper. See **§4c Language and transcription engine**.
- `notify_webhook` (string, optional): Webhook URL to notify when job completes. If not provided, uses `WEBHOOK_URL` from server config.

**Constraints:**
- **Documents:** Maximum 10MB (configurable via `MAX_DOCUMENT_SIZE_MB`)
- **Spreadsheets:** Maximum 5MB (configurable via `MAX_SPREADSHEET_SIZE_MB`), max 2,000 rows (configurable via `MAX_SPREADSHEET_ROWS`)
- **Images:** Maximum 10MB
- **Audio:** Maximum 500MB (configurable via `MAX_AUDIO_SIZE_MB`)
- **Rate Limiting:** `INGESTION_RATE_LIMIT` (default 10 req/s per IP) with burst `INGESTION_RATE_BURST` (default 20); also limits concurrent jobs (`MAX_CONCURRENT_JOBS`, default 30) and queue depth (`QUEUE_DEPTH_REJECT_THRESHOLD`, default 500). See **Rate Limits & Constraints** section.

**Response (202 Accepted):**
```json
{
  "job_id": "job_abc123def456",
  "status": "pending",
  "status_url": "http://localhost:8080/v1/documents/job_abc123def456"
}
```

**Error Examples:**
- `400 Bad Request`: No file provided or file parse error
- `400 Bad Request`: Invalid file type (e.g., `.exe` upload)
- `400 Bad Request`: File exceeds size limit (`file_too_large`)
- `400 Bad Request`: CSV/Excel exceeds row limit
- `400 Bad Request`: Unknown `language` code (`invalid_language`)
- `400 Bad Request`: `num_speakers` is not a whole number ≥ 1, or comes without `diarize=true` (`invalid_num_speakers`)
- `429 Too Many Requests`: Rate limit exceeded (100 req/sec per IP)
- `500 Internal Server Error`: Failed to save or queue job

**Examples:**

**Upload image with inferences (requires vLLM):**
```bash
curl -X POST http://localhost:8080/v1/documents/upload \
  -F "file=@screenshot.png" \
  -F "features=inferences" \
  -F "notify_webhook=https://myapp.com/webhook"
```

**Upload audio (transcription only):**
```bash
curl -X POST http://localhost:8080/v1/documents/upload \
  -F "file=@meeting_recording.mp3" \
  -F "notify_webhook=https://myapp.com/webhook"
```

**Upload audio in a known language (skips language detection):**
```bash
curl -X POST http://localhost:8080/v1/documents/upload \
  -F "file=@interview.wav" \
  -F "language=es"
```

**Upload audio with speaker diarization:**
```bash
curl -X POST http://localhost:8080/v1/documents/upload \
  -F "file=@meeting_recording.mp3" \
  -F "diarize=true"
```

**Upload audio of a meeting with more than 8 speakers (diarized with pyannote):**
```bash
curl -X POST http://localhost:8080/v1/documents/upload \
  -F "file=@assembly.wav" \
  -F "diarize=true" \
  -F "num_speakers=12"
```

**Upload audio with inferences (requires vLLM):**
```bash
curl -X POST http://localhost:8080/v1/documents/upload \
  -F "file=@conference.wav" \
  -F "features=inferences" \
  -F "notify_webhook=https://myapp.com/webhook"
```

**Upload PDF with inferences and inference embeddings (slower, includes vectors):**
```bash
curl -X POST http://localhost:8080/v1/documents/upload \
  -F "file=@report.pdf" \
  -F "features=inferences,inference_embeddings"
```

**Upload PDF (basic processing, no extra features):**
```bash
curl -X POST http://localhost:8080/v1/documents/upload \
  -F "file=@report.pdf"
```

---

### 4. Get Job Status (Polling)

**Endpoint:** `GET /v1/documents/{job_id}`

**Description:** Poll the status of a document processing job. Returns the current pipeline step and status only. **Does not return results** — use the `/download` endpoint once the job is `completed`.

> **Note:** This endpoint is designed for lightweight polling. It will never include text, chunks, embeddings, or entities in its response. For results, use [`GET /v1/documents/{job_id}/download`](#5-download-job-results).

**Path Parameters:**
- `job_id` (string, required): The job ID returned from job creation.

**Response (200 OK):**

**Pending/Processing:**
```json
{
  "job_id": "job_xyz789abc",
  "status": "processing",
  "current_step": "embedding",
  "created_at": "2025-03-16T10:30:00Z"
}
```

**Completed:**
```json
{
  "job_id": "job_xyz789abc",
  "status": "completed",
  "current_step": "completed",
  "created_at": "2025-03-16T10:30:00Z",
  "steps": {
    "extraction": "completed",
    "embeddings": "completed",
    "entities": "completed",
    "metadata": "completed"
  }
}
```

**Failed:**
```json
{
  "job_id": "job_xyz789abc",
  "status": "failed",
  "current_step": "extracting",
  "error": "docling: unsupported PDF version",
  "created_at": "2025-03-16T10:30:00Z"
}
```

**Response Fields:**
| Field | Type | Description |
|-------|------|-------------|
| `job_id` | string | The job identifier |
| `status` | string | Overall job status (see lifecycle below) |
| `current_step` | string | The pipeline step currently executing or last executed |
| `created_at` | string | ISO 8601 timestamp of job creation |
| `steps` | object | Per-stage status map (`processing` or `completed`). Only present while processing or on completion. |
| `error` | string | Error code (only when `status=failed`) |

**Error Examples:**
- `404 Not Found`: Job ID does not exist
- `500 Internal Server Error`: Failed to retrieve job status

**Job Status Lifecycle:**

All jobs follow the same pipeline stages regardless of file type (documents, audio, images, spreadsheets):

1. `pending` — Job created, waiting for the first stage
2. `extracting` — Extracting content from the file (PDF text, spreadsheet parsing)
3. `transcribing` — Audio job being transcribed by the audio worker
4. `analyzing_image` — Image job being analysed by the image worker (OCR, and description with `full`)
5. `processing` — Reserved; not currently emitted
6. `embedding` — Generating text embeddings via the configured OpenAI-compatible backend
7. `entities` — Extracting named entities and PII (GLiNER model + regex patterns)
8. `inferences` — Generating micro-inferences with the configured LLM backend (part of both `rag` and `full` profiles)
9. `completed` — All processing complete, results available via `/download`
10. `failed` — Job failed at any stage; check the `error` field in the response
11. `cancelled` — Job cancelled through `POST /v1/documents/{job_id}/cancel`

`metadata` is **not** a job status: metadata extraction is a pipeline *step* (it appears in
`steps`) that runs between `entities` and `inferences`.

**Pipeline by File Type:**

| File Type | Pipeline Stages | Notes |
|-----------|-----------------|-------|
| **Documents** (PDF, DOCX, etc.) | extracting → embedding → entities → metadata → inferences → completed | Docling extracts text, then standard NLP pipeline |
| **Audio** (MP3, WAV, etc.) | extracting (transcription) → embedding → entities → metadata → inferences → completed | Whisper (or Qwen3-ASR for Chinese on GPU) transcribes audio (VAD applied); with `diarize=true` the transcript is split by speaker (see §4b). |
| **Images** (JPG, PNG, etc.) | extracting (analysis) → embedding → entities → metadata → inferences → completed | image-analyzer extracts the visible TEXT (`/analyze`); `full` also requests a semantic description (`/describe`, single field, never embedded). Text is processed through the downstream stages. |
| **Spreadsheets** (CSV, XLSX, etc.) | extracting → embedding → entities → metadata → inferences → completed | Rows flattened into text blocks (max 2,000 rows), then standard pipeline |

> **Profiles compose stages.** The table above describes `full` (default). With `profile=rag`, `entities` and `metadata` are skipped; the entry stage and `embeddings`/`inferences` still run. See **§3b Processing Profiles**.

**Status Transitions:**
```
pending → extracting → embedding → entities → metadata → inferences → completed
                             ↓
                           failed (at any stage)
```

**Response Format for Different Stages:**

When job is `extracting`:
```json
{"status": "extracting", "current_step": "extracting"}
```

When job is processing:
```json
{"status": "embedding", "current_step": "embedding"}
```

When job is completed:
```json
{
  "status": "completed",
  "current_step": "completed",
  "steps": {
    "extraction": "completed",
    "embeddings": "completed",
    "entities": "completed",
    "metadata": "completed"
  }
}
```

When job fails:
```json
{
  "job_id": "job_xyz789abc",
  "status": "failed",
  "current_step": "embedding",
  "error": "embedding_error",
  "created_at": "2025-03-16T10:30:00Z"
}
```

There is no `detail` field in this response: the failure reason goes in `error`. The
`{"error": …, "detail": …}` envelope belongs to HTTP error responses, not to a job that
completed the polling call successfully.

**Example:**
```bash
curl http://localhost:8080/v1/documents/job_xyz789abc
```

---

### 3b. Processing Profiles (`rag` | `full`)

Every job accepts an optional `profile`, either per file in `/v1/documents/{process,upload}` or per document in a batch. Omitted values default to `full`; a batch document without a profile inherits the batch-level profile.

| Profile | Downstream stages |
|---------|-------------------|
| `rag` | entry stage + chunking + `embeddings` + `inferences`; no `entities`, no `metadata`, no image description |
| `full` | `rag` + `entities` + `metadata`; image jobs also call `/describe` |

The entry stage is selected by file type (`extraction` for documents/spreadsheets, `audio`, `image`); the profile composes the downstream stages and never overrides the type. Invalid values return `400 invalid_profile`; in a batch, an invalid per-document profile is reported in `rejected[]` and does not affect its siblings (all documents invalid → `400`).

**Example:**
```bash
curl -X POST http://localhost:8080/v1/documents/process \
  -H "Content-Type: application/json" \
  -d '{"document_url": "https://example.com/doc.pdf", "profile": "rag"}'
```

---

### 4a. Features Parameter

**Overview:** The `features` parameter carries optional extras. It is passed during job creation (in both `/v1/documents/upload` and `/v1/documents/process` endpoints). Stage composition is driven by the processing `profile`; `inferences` remains accepted for backward compatibility and `inference_embeddings` adds vectors to the inference results at finalization.

**Currently Supported Features:**

#### `inferences`
Enables micro-inferences (short, actionable insights) from the extracted text.
The `inferences` step is already part of both `rag` and `full`, so this flag is
kept for backward compatibility with older clients.

**Requirements:**
- `inference-worker` service must be running
- An OpenAI-compatible inference backend configured via `INFERENCE_BASE_URL` / `INFERENCE_MODEL`
- The orchestrator must be able to reach the inference-worker via RabbitMQ

**Pipeline Impact:**
- The entry stage dispatches inference chunks independently of `entities`.
- Stage order: `extraction → embeddings → entities → metadata → inferences → completed` (`entities` and `metadata` are absent under `profile=rag`).
- Backend latency and text length determine the added time.

**Output Format:**
When job completes with `features: ["inferences"]`, the `/v1/documents/{job_id}/download` response includes an `inferences` array:

```json
{
  "job_id": "job_xyz789abc",
  "inferences": [
    {
      "text": "Document discusses quarterly revenue growth of 15%",
      "type": "insight",
      "confidence": 0.92
    },
    {
      "text": "Three key risks identified: supply chain, market competition, regulatory changes",
      "type": "summary",
      "confidence": 0.88
    }
  ]
}
```

#### `inference_embeddings`
Generates vector embeddings for each micro-inference text using BGE-M3. This enables semantic search and similarity matching on inference results.

**Requirements:**
- `inferences` feature must also be enabled (this feature has no effect without inferences)
- Remote embeddings backend reachable at `EMBEDDINGS_BASE_URL` (OpenAI-compatible `POST /v1/embeddings`, model `EMBEDDINGS_MODEL`)
- No local model is loaded; a total backend failure fails the job (partial failure is reported as `embeddings_degraded: true`)

**Pipeline Impact:**
- Does NOT add a separate pipeline stage (inference embeddings are generated during job finalization)
- Increases finalization time depending on the number of inferences and backend throughput

**Output Format:**
When job completes with `features: ["inferences", "inference_embeddings"]`, each inference in the `inferences` array includes an `embedding` field:

```json
{
  "job_id": "job_xyz789abc",
  "inferences": [
    {
      "text": "Document discusses quarterly revenue growth of 15%",
      "confidence": 0.92,
      "embedding": [-0.123, 0.456, -0.789, ...]  // 1024-dimensional vector
    }
  ]
}
```

**Performance Note:**
Inference-embedding generation is backend-bound and runs during job finalization. For faster results without embeddings, use only `features=inferences`.

**Feature Validation:**
- Only `inferences` and `inference_embeddings` are accepted.
- Feature names are **normalized to lowercase** and automatically **deduplicated**.
- Invalid and duplicate feature names are **silently ignored** with a warning logged + metric increment.
- There is no count or name-length limit: unsupported values are simply dropped.
- If **all features are invalid**, the job processes normally without the optional stages.
- Features are validated and stored in Redis **before** the job is marked as created (ensuring data consistency).

**Examples:**

**Request with inferences (will add inferences stage):**
```bash
curl -X POST http://localhost:8080/v1/documents/upload \
  -F "file=@document.pdf" \
  -F "features=inferences"
```

**Request with inferences and embeddings (slower, includes vectors):**
```bash
curl -X POST http://localhost:8080/v1/documents/upload \
  -F "file=@document.pdf" \
  -F "features=inferences,inference_embeddings"
```

**Request with invalid feature (ignored, job processes normally):**
```bash
curl -X POST http://localhost:8080/v1/documents/upload \
  -F "file=@document.pdf" \
   -F "features=nonexistent_feature"
# Output: warning logged, job runs without extra stages
```

Invalid feature names never cause a request failure: they are filtered out and
the job proceeds with the remaining valid features. A request with only invalid
features runs the standard pipeline.

| Scenario | Behaviour |
|----------|-----------|
| Invalid feature name | Warning logged, feature ignored, job proceeds |
| Duplicate features | Warning logged, feature included once |
| Only invalid features | Job runs without optional stages |

**Feature Validation Metrics:**

Invalid features are tracked in the Prometheus metric `ia_text_invalid_features_total`:

```
ia_text_invalid_features_total{reason="unknown_feature"} 5
ia_text_invalid_features_total{reason="duplicate"} 3
```

---

### 4b. Speaker diarization

**Overview:** with `diarize=true` the audio-worker transcribes and diarizes the audio at the same time, gives each transcribed word to a speaker and rebuilds the segments so that each one belongs to a single speaker. The diarization services run on CPU in the base Compose stack and on GPU with `docker-compose.gpu.yml`. On CPU, Nemotron takes about 1/25 of the audio length, but pyannote takes about as long as the audio, and up to twice as long while whisper transcribes on the same CPU: raise `PYANNOTE_TIMEOUT` (default 300 s) for audios of more than a couple of minutes.

1. Diarizer: Nemotron 3 Diarization (`nemotron` service), which finds the number of speakers on its own and handles up to 8. With `num_speakers` above 8, pyannote community-1 (`pyannote` service) with that number. The worker checks that the diarizer is deployed (`NEMOTRON_URLS` / `PYANNOTE_URLS`) before transcribing; if it is not, the job fails without calling the transcription engine.
2. Transcription and diarization run in parallel. The engine returns word timestamps (`word_timestamps=true` in `/transcribe`). If either service fails, the job fails: there is no fallback to a transcript without speakers.
3. Each word goes to the speaker turn that overlaps it the most or, when none does, to the nearest one. Ties go to the turn closest to the middle of the word, then to the one that starts first.
4. Segments are rebuilt from the words: a segment ends where the engine ended one, at every change of speaker and after every word that ends a sentence (`.?!。？！`). Speakers are renamed `int1`, `int2`… in order of their first word; a speaker of the diarizer without words does not appear.
5. Chunks hold whole segments up to `AUDIO_CHUNK_MAX_CHARS` (1500) characters, whatever their speaker, and list their speakers in `speakers`. Speaker labels never go into `text`, so embeddings, entities and inferences receive the same text as without diarization.

Labels only identify speakers within one job: `int1` in two jobs is not the same person (there is no speaker identification). Without `diarize`, the output is the transcript as before, with `has_diarization: false` and no `speaker` or `speakers` fields.

**Example:**
```bash
curl -X POST http://localhost:8080/v1/documents/upload \
  -F "file=@meeting_recording.mp3" \
  -F "diarize=true"
```

---

### 4c. Language and transcription engine

**Overview:** for audio jobs the audio-worker picks the language and the transcription engine before transcribing:

1. Language: the `language` form field if present; otherwise whisper detects it (`POST /detect-language`, first 30 s of speech).
2. Engine: `zh` and `yue` go to the `qwen-asr` service (Qwen3-ASR-1.7B with its forced aligner) when it is deployed, which only happens with `docker-compose.gpu.yml`. Every other language, and Chinese without GPU, goes to whisper (large-v3-turbo).
3. Transcription: the chosen engine receives the language, so it does not detect it again.

Both engines return the same contract (`text`, `language`, `duration`, `model`, `segments`). Qwen3-ASR segments are cut at sentence punctuation (`.?!。？！`). `metadata_audio.language` holds the language used. If the chosen engine fails, the job fails (there is no fallback to the other engine).

---

### 5. Download Job Results

**Endpoint:** `GET /v1/documents/{job_id}/download`

**Description:** Download the full processing results for a completed job. Returns JSON containing text, chunks, embeddings, entities, metadata, and (for media jobs) the explicit media fields described below. Embeddings are compressed at the field level using gzip+base64 (see `embedding_compressed` field). **Available when the job is `completed` or `failed`** (a failed job still has partial results on disk). Otherwise the endpoint answers `400 job_not_ready`.

> **Note:** This endpoint reads results from the filesystem. Always check job status via `GET /v1/documents/{job_id}` before calling this endpoint.

**Media fields (image/audio jobs):**

- `image_ocr_text` — text visible in the image (also the common `text` field).
- `image_description` — semantic description; a string for `full`, `null` for `rag` (always present for image jobs, never chunked or embedded).
- `metadata_image` — `{language, description}`.
- `metadata_audio` — `{language, duration_seconds, segment_count, asr_model, has_diarization}`; with diarization, also `diarization_model` and `speakers`: one `{id, speech_seconds, turns}` per speaker in order of appearance (`speech_seconds` adds up the speaker's segments; a turn is a run of consecutive segments of the speaker).
- `audio_segments` — timed transcript segments `{start, end, start_offset, end_offset, speaker, text}`: `start`/`end` in seconds, `start_offset`/`end_offset` the position of the segment in `text` (to take an entity to its segment and speaker), and `speaker` only with diarization.
- Audio chunks also carry `start`/`end` (seconds of their first and last segment) and, with diarization, `speakers` (in order of appearance).
- `embeddings_degraded` — `true` when the embeddings backend failed for part of the batch (successful vectors are kept).

**Path Parameters:**
- `job_id` (string, required): The job ID returned from job creation.

**Query Parameters:**
- `compression` (string, optional): Set to `raw` to receive results without any field-level compression (embeddings as plain float arrays). Default: field-level compression enabled.

**Response Headers:**
```
Content-Disposition: attachment; filename=results_job_xyz789abc.json
Content-Type: application/json
```

**Response Body (JSON):**
```json
{
  "job_id": "job_xyz789abc",
  "status": "completed",
  "created_at": "2025-03-16T10:30:00Z",
  "completed_at": "2025-03-16T10:35:00Z",
  "text": "extracted text content...",
  "chunks": [
    {
      "chunk_id": "chunk_0",
      "text": "First paragraph...",
      "start_offset": 0,
      "end_offset": 128,
      "token_count": 25,
      "embedding_compressed": "H4sIAAAAAAAC/wuOTS1KzEvJL0pVAOGSSJCSgZlCUWp+cUlqRVpqRWJJEZBSWJqXnFpSmZpXXFGal5yak1pSmZpXXFGal1qQnFqRWlpRWlJRmlGaV1RcWpJfVFJZkllQmFqUnVpSmZpXXFGal1qQnFqRWlpRWlJRmlGaV1RcWpJfVFJZkllQmFqUnVpSmZpXXFGal1qQnFqRWlpRWlJRmlGaV1RcWpJfVFJZkllQmFqUXloRWlqAk5lSmpBZU5ZUUlVSYnJOam1panHpGZk1eZkpFZk1ickppQUFHVapZFgAAAA=="
    }
  ],
  "entities": [
    {
      "text": "John Doe",
      "label": "PERSON",
      "confidence": 0.95,
      "chunk_id": "chunk_0",
      "start": 10,
      "end": 18
    }
  ],
  "document_metadata": {
    "mime_type": "application/pdf",
    "size_bytes": 1024000,
    "pages": 10,
    "filename": "report.pdf",
    "author": "Jane Smith",
    "title": "Q1 Report",
    "creation_date": "2025-01-15",
    "sha256": "abc123def456..."
  },
  "text_metadata": {
    "language": "en",
    "word_count": 5432
  }
}
```

**Audio fields with diarization** (other fields as above):
```json
{
  "metadata_audio": {
    "language": "es",
    "duration_seconds": 140.0,
    "segment_count": 41,
    "asr_model": "faster-whisper-large-v3-turbo",
    "has_diarization": true,
    "diarization_model": "nemotron-3-diarization",
    "speakers": [
      {"id": "int1", "speech_seconds": 47.5, "turns": 3},
      {"id": "int2", "speech_seconds": 80.65, "turns": 3}
    ]
  },
  "audio_segments": [
    {"start": 32.48, "end": 33.26, "start_offset": 621, "end_offset": 635, "speaker": "int1", "text": "Buenas tardes."},
    {"start": 33.46, "end": 34.72, "start_offset": 636, "end_offset": 660, "speaker": "int2", "text": "Buenas tardes, ¿qué tal?"}
  ],
  "chunks": [
    {
      "chunk_id": "chunk_000",
      "text": "...",
      "start_offset": 0,
      "end_offset": 1457,
      "token_count": 364,
      "start": 0.86,
      "end": 104.01,
      "speakers": ["int1", "int2"],
      "embedding_compressed": "H4sI..."
    }
  ]
}
```

**Error Examples:**
- `404 Not Found`: Job ID does not exist or results file not found
- `425 Too Early` / `400 Bad Request`: Job is not yet completed
- `500 Internal Server Error`: Failed to read results file

**Example:**
```bash
# Download results (embeddings compressed at field level by default)
curl -o results.json http://localhost:8080/v1/documents/job_xyz789abc/download

# Download results with raw embeddings (uncompressed)
curl http://localhost:8080/v1/documents/job_xyz789abc/download?raw=true | jq .
```

---

## Result sub-resources

These endpoints read the finalized results file and require
`status=completed` (otherwise `400 job_not_ready`).

### 6. Cancel Job

**Endpoint:** `POST /v1/documents/{job_id}/cancel`

Marks a non-terminal job as `cancelled` and removes it from `active_jobs`.
Workers check the status between stages and abort cooperatively; the job is not
deleted.

```bash
curl -X POST http://localhost:8080/v1/documents/{job_id}/cancel
```

```json
{"message": "job cancelled", "job_id": "…", "status": "cancelled"}
```

Terminal jobs return `409 job_not_cancellable`.

### 7. Document graph

**Endpoint:** `GET /v1/documents/{job_id}/graph`

Returns `{job_id, nodes[], edges[]}` for graph-database ingestion.

### 8. Vectors

**Endpoint:** `GET /v1/documents/{job_id}/vectors`

Returns chunks and inferences with optional embeddings.

| Query | Default | Meaning |
|---|---|---|
| `embeddings` | `true` | Include embedding vectors |
| `fields` | `chunks,inferences` | Comma-separated sections |
| `page_chunks` / `limit_chunks` | `1` / `100` | Chunk pagination |
| `page_inferences` / `limit_inferences` | `1` / `100` | Inference pagination |

### 9. Entities

**Endpoint:** `GET /v1/documents/{job_id}/entities`

Returns `{job_id, entities[]}` with `entity_id`, `label`, `text` and
`confidence`.

### 10. Inferences

**Endpoint:** `GET /v1/documents/{job_id}/inferences`

Returns `{job_id, inferences[]}` with `inference_id`, `chunk_id`, `text`,
`confidence` and resolved `entity_refs` / `entity_id_refs`.

| Query | Default | Meaning |
|---|---|---|
| `page_inferences` / `limit_inferences` | `1` / `100` | Pagination |

All four sub-resource endpoints return `400 invalid_job_id` for malformed IDs
and `404 not_found` when results do not exist.

### 11. Delete Job

**Endpoint:** `DELETE /v1/documents/{job_id}`

Removes the job from Redis and its results file from disk. **Only terminal jobs can be
deleted**: `completed` or `failed`. Anything still running must be cancelled first.

```bash
curl -X DELETE http://localhost:8080/v1/documents/job_xyz789abc
```

Successful deletion answers `200 OK` with a small acknowledgement body:

```json
{"message": "job deleted", "job_id": "job_xyz789abc"}
```

- `200 OK`: the job and its results were removed.
- `400 invalid_job_id`: malformed ID.
- `404 job_not_found`: no such job (already deleted, or expired by TTL).
- `409 job_in_progress`: the job is still running (`pending`, `extracting`, `transcribing`,
  `analyzing_image`, `processing`, `embedding`, `entities`, `inferences`, `cancelled`).
  Cancel it with `POST …/cancel` and let the workers stop before deleting.
- `500 internal_error`: the datastore refused the deletion.

> **Not idempotent**: a second `DELETE` on the same job returns `404 job_not_found`, not a
> success. Treat 404 as "already gone" in your client.

## Data Models

### Job Status
Possible values: `pending`, `extracting`, `transcribing`, `analyzing_image`, `processing`, `embedding`, `entities`, `inferences`, `completed`, `failed`, `cancelled`

### Entity Object
```json
{
  "text": "entity text",
  "label": "ENTITY_TYPE",
  "confidence": 0.95,
  "chunk_id": "chunk_0",
  "start": 10,
  "end": 25
}
```

**Entity Labels:**

**From Regex Extractor:**
- `EMAIL` — Email addresses
- `PHONE` — Phone numbers
- `CREDIT_CARD` — Credit card numbers
- `IBAN_ES` — Spanish IBAN
- `IBAN_INTL` — International IBAN
- `DNI_ES` — Spanish National ID
- `NIF_ES` — Spanish Tax ID (individuals)
- `CIF_ES` — Spanish Tax ID (companies)
- `VAT_ES` — Spanish VAT number
- `LICENSE_PLATE_ES` — Spanish license plates
- `CRYPTO_BTC_ADDRESS` — Bitcoin addresses
- `GEOLOCATION_DD` — GPS coordinates (decimal degrees)
- `GEOLOCATION_DMS` — GPS coordinates (degrees/minutes/seconds)
- `URL` — URLs
- `IPV4` — IPv4 addresses
- `MAC_ADDRESS` — MAC addresses
- `PASSPORT_EU` — EU passports
- `HASHTAG` — Social hashtags
- `SOCIAL_MENTION` — Social media mentions (@mentions)
- `DATE` — Dates

**From GLiNER ML Model:**
- `PERSON` — Person names
- `ORGANIZATION` — Organization names
- `LOCATION` — Geographic locations
- `MONEY` — Monetary amounts

### Chunk Object
```json
{
  "chunk_id": "chunk_0",
  "text": "chunk text content",
  "start_offset": 0,
  "end_offset": 256,
  "token_count": 50
}
```

### Metadata Object
```json
{
  "mime_type": "application/pdf",
  "size_bytes": 1024000,
  "pages": 10,
  "filename": "document.pdf",
  "author": "Jane Doe",
  "title": "Document Title",
  "creation_date": "2025-01-15",
  "sha256": "abc123def456..."
}
```

---

## External Service Requirements

The orchestrator depends on external services for different processing stages. All services can be **optionally air-gapped** (run without internet) by mounting pre-downloaded model files.

**Required Services:**

| Service | Purpose | Input | Output | Notes |
|---------|---------|-------|--------|-------|
| **Docling** | Document extraction | PDF, DOCX, PPTX, images | Extracted text, chunks, markdown | HTTP service; handles Documents category |
| **Whisper** | Language detection + audio transcription | MP3, WAV, M4A, OGG, FLAC | Language; transcript text (VAD applied), with word timestamps on request | Runs as the `whisper` service in this repo; handles Audio category |
| **Qwen3-ASR** (GPU only) | Chinese transcription | Audio decoded with ffmpeg | Same contract as Whisper | Runs as the `qwen-asr` service with `docker-compose.gpu.yml` |
| **Nemotron 3 Diarization** | Speaker diarization, up to 8 speakers | Audio decoded with ffmpeg | Speaker turns | Runs as the `nemotron` service (CPU, or GPU with `docker-compose.gpu.yml`); only with `diarize=true` |
| **pyannote community-1** | Speaker diarization with more than 8 speakers | Audio decoded with ffmpeg + number of speakers | Speaker turns | Runs as the `pyannote` service (CPU, or GPU with `docker-compose.gpu.yml`); only with `num_speakers` > 8 |
| **image-analyzer** (Multimodal LLM) | Image OCR + optional description | JPG, PNG, WEBP, BMP | OCR text (`/analyze`); semantic description (`/describe`, `full` only) | OpenAI-compatible vision LLM; runs as image-analyzer service; handles Images category |
| **BAAI/bge-m3** | Text embedding generation | Text chunks | 1024-dimensional vectors | Remote `POST /v1/embeddings` backend (`EMBEDDINGS_BASE_URL`); air-gapped compatible |
| **GLiNER** | Named entity recognition | Text | Entity spans with labels and confidence | NER model; runs in entities-worker; air-gapped compatible; offline-critical |
| **Regex Entity Extractor** | PII/Pattern extraction | Text | Regex-matched entities (EMAIL, PHONE, etc.) | HTTP service; runs in entities-worker; air-gapped compatible |
| **vLLM** (optional) | Inference generation | Text | Micro-inferences/insights | Only used when `features: ["inferences"]` is set; requires inference-worker |

**Request/Response Contract (Agnostic to Implementation):**

These specifications define what each service MUST receive and return. Specific implementations (vLLM, Replicate, local models, etc.) are interchangeable as long as they respect these contracts.

**1. Docling (Document Extraction)**
```
Input:  File (PDF, DOCX, PPTX, etc.) or file URL
Output: {
  "text": "full extracted text",
  "chunks": [{"text": "...", "page": 1, "..."}],
  "metadata": {"pages": 10, "title": "...", "..."}
}
```

**2. Whisper (Audio Transcription) and Qwen3-ASR**

Language detection (whisper only, `POST /detect-language`):
```
Input:  Audio file
Output: {"language": "es", "probability": 0.99}
```

Transcription (`POST /transcribe`, same contract in both services):
```
Input:  Audio file (MP3, WAV, etc.), optional language, optional word_timestamps (default false)
Output: {
  "text": "Transcribed text",
  "language": "en",
  "duration": 142.5,
  "model": "faster-whisper-large-v3-turbo",
  "segments": [{"start": 0.0, "end": 4.6, "text": "...",
                "words": [{"start": 0.0, "end": 0.4, "text": " Hello"}]}]
}
```
`words` is only returned with `word_timestamps=true`.

**2b. Nemotron and pyannote (Speaker Diarization)**

Diarization (`POST /diarize`, same contract in both services):
```
Input:  Audio file; pyannote also accepts num_speakers (>= 1, found on its own when not given)
Output: {
  "duration": 142.5,
  "model": "nemotron-3-diarization",
  "turns": [{"start": 0.5, "end": 4.6, "speaker": "int1"}, {"start": 4.2, "end": 9.1, "speaker": "int2"}]
}
```
Turns are sorted by start and labelled `int1`, `int2`… in order of first appearance; they overlap when people talk at once.

**3. image-analyzer (Image Text Extraction)**
```
Input:  Image file (JPG, PNG, etc.) + optional prompt
Output: {
  "extracted_text": "Text visible in the image (OCR via vision LLM)",
  "language": "es",
  "description": null,
  "confidence": 1.0
}
```

**4. BAAI/bge-m3 (Embeddings)**
```
Input:  Text chunk
Output: [0.123, 0.456, ..., 0.789]  # 384-dim float array
```

**5. GLiNER (NER)**
```
Input:  Text
Output: [
  {"entity": "John Doe", "label": "PERSON", "confidence": 0.95, "start": 0, "end": 8},
  ...
]
```

**6. Regex Entity Extractor (PII)**
```
Input:  Text
Output: {
  "EMAIL": ["user@example.com", ...],
  "PHONE": ["+1-555-1234", ...],
  "CREDIT_CARD": ["****-****-****-1234", ...],
  ...
}
```

**7. vLLM (Inferences) — Optional**
```
Input:  {
  "text": "...",
  "prompt": "Extract 2-3 key insights from this text"
}
Output: {
  "inferences": [
    "Insight 1",
    "Insight 2",
    ...
  ]
}
```

**Air-Gapped Deployment:**
For offline use, all services except Docling can run without internet. Pre-download models and mount them:
- BAAI/bge-m3 → `embeddings-worker`
- GLiNER → `entities-worker`
- Whisper → inference worker
- vLLM models → inference worker

See `AGENTS.md` → "Air-Gapped Deployment" for detailed setup.

---

## Rate Limits & Constraints

**Admission Control** (enforced by the orchestrator on job ingestion; see `cmd/orchestrator/handlers/admission.go`):

| Check | Default | On Limit |
|-------|---------|----------|
| **Rate limit** (token bucket per IP) | `INGESTION_RATE_LIMIT` = 10 req/s, burst `INGESTION_RATE_BURST` = 20 | `429 Too Many Requests` |
| **Concurrent jobs** (active jobs in Redis) | `MAX_CONCURRENT_JOBS` = 30 | `503 Service Unavailable` |
| **Queue depth** (pending messages in extract queue) | `QUEUE_DEPTH_REJECT_THRESHOLD` = 500 | `503 Service Unavailable` |

`429` and `503` responses include a `Retry-After` header. The `bin/client` honors it with exponential backoff.

**File Size Constraints:**

| File Type | Max Size | Configurable Via |
|-----------|----------|------------------|
| Documents (PDF, DOCX, etc.) | 10 MB | `MAX_DOCUMENT_SIZE_MB` |
| Spreadsheets (CSV, XLSX) | 5 MB | `MAX_SPREADSHEET_SIZE_MB` |
| Images (JPG, PNG, etc.) | 10 MB | `MAX_DOCUMENT_SIZE_MB` |
| Audio (MP3, WAV, etc.) | 500 MB | `MAX_AUDIO_SIZE_MB` |

**Data Constraints:**

| Constraint | Limit | Configurable Via |
|-----------|-------|------------------|
| Spreadsheet rows | 2,000 rows | `MAX_SPREADSHEET_ROWS` |
| Job TTL (time to keep results) | 24 hours | `JOB_TTL` |
| Job timeout | 60 minutes | `JOB_TIMEOUT` |
| Concurrent jobs per orchestrator | 30 (default) | `MAX_CONCURRENT_JOBS` |

**Batch Sizes (worker-level):**

| Worker | Variable | Default | Notes |
|--------|----------|---------|-------|
| Embeddings (GPU) | `EMBEDDING_BATCH_SIZE_GPU` | 64 | Local chunk batching |
| Embeddings (CPU) | `EMBEDDING_BATCH_SIZE_CPU` | 2 | Local chunk batching |
| Embeddings (request) | `EMBEDDINGS_BATCH_SIZE` | 32 | Texts per backend request |
| Entities (GLiNER) | `GLINER_BATCH_SIZE` | 16 | Default used by the batching loop in `entities_worker.py` |

**Response Time Estimates** (rough, depends on file size and server load):
- **Documents (10MB PDF):** 10–30 seconds
- **Audio (1 hour):** 30–60 seconds (transcription time varies)
- **Images (10MB):** 5–15 seconds
- **Spreadsheets (500 rows):** 5–10 seconds
- **With inferences:** Backend-dependent; adds LLM latency

---

## Configuration

### Server Configuration

Environment variables (set in `docker-compose.yml` or `.env`):

| Variable | Default | Description |
|----------|---------|-------------|
| `HTTP_PORT` | 8080 | HTTP server port |
| `LOG_LEVEL` | info | Logging level (debug, info, warn, error) |
| `JOB_TIMEOUT` | 60m | Maximum time to process a single job |
| `JOB_TTL` | 24h | Time to keep completed job results in Redis |
| `MAX_RETRIES` | 3 | Max retries for failed pipeline stages |
| `RETRY_DELAY` | 1s | Delay between retries |
| `ENTITY_TYPES` | PERSON,ORGANIZATION,LOCATION | Default entity types to extract |
| `MAX_SPREADSHEET_ROWS` | 2000 | Max rows allowed in CSV/Excel |
| `MAX_SPREADSHEET_SIZE_MB` | 5 | Max size for spreadsheet files |
| `MAX_DOCUMENT_SIZE_MB` | 10 | Max document size for base64 and file upload (MB) |
| `UPLOAD_PATH` | /app/data/uploads | Where to store uploaded files |
| `RESULTS_PATH` | /app/data/results | Where to store result files |

### Infrastructure Services

- **RabbitMQ:** `RABBITMQ_URL` (default: `amqp://guest:guest@rabbitmq:5672`) <!-- NOTE: Do not use guest:guest in production. See .env.example for guidance. -->
- **Redis:** `REDIS_URL` (default: `redis://redis:6379`)
- **Docling (Extraction):** `DOCLING_URL` (default: `http://localhost:8000`)
- **Regex Entity Extractor:** `REGEX_ENTITY_EXTRACTOR_URL` (default: `http://regex-entity-extractor:8081`)

---



## Webhook Notifications

When a job completes or fails, the completion worker can notify a webhook
endpoint. Per-job webhooks are read from the job metadata and fall back to the
global `WEBHOOK_URL`.

**Webhook Request:**
```
POST {webhook_url}
Content-Type: application/json

{
  "job_id": "job_xyz789abc",
  "status": "completed",
  "download_url": "http://api/v1/documents/job_xyz789abc/download",
  "completed_at": "2025-03-16T10:30:00Z",
  "error": "..."   // only when status=failed
}
```

When a `webhook_secret` is configured, the request includes
`X-Webhook-Signature` (HMAC-SHA256 of the JSON body) and
`X-Webhook-Timestamp` headers.

---

## Error Handling

### HTTP Status Codes and Error Responses

**All error responses follow this format:**
```json
{
  "error": "error_code",
  "detail": "Human-readable error message"
}
```

### Complete Error Reference

| HTTP Status | Error Code | Cause | Example |
|-------------|-----------|-------|---------|
| **400** | `invalid_request` | Malformed JSON or missing required fields | Missing `file` in multipart form |
| **400** | `invalid_input` | Validation failed (e.g., SSRF attempt, invalid JSON) | Suspicious URL in `document_url` |
| **400** | `invalid_file_type` | Uploaded file type not supported | Uploading `.exe` or `.zip` file |
| **400** | `file_too_large` | File exceeds size limit (see constraints table) | 15MB PDF when limit is 10MB |
| **400** | `too_many_rows` | CSV/Excel file exceeds row limit | 3,000 rows in spreadsheet when limit is 2,000 |
| **400** | `csv_parse_error` | Spreadsheet could not be parsed | Corrupt CSV or unreadable XLSX |
| **400** | `invalid_filename` | Rejected filename | Path traversal or empty name |
| **400** | `invalid_profile` | `profile` is neither `rag` nor `full` | `"profile": "fast"` |
| **400** | `invalid_language` | `language` is not a language code supported by faster-whisper | `language=spanish` |
| **400** | `invalid_num_speakers` | `num_speakers` is not a whole number ≥ 1, or comes without `diarize=true` | `num_speakers=0` |
| **400** | `invalid_job_id` | Job ID does not match the expected format | `GET /v1/documents/abc` |
| **409** | `job_in_progress` | Cannot delete a job that is still running | `DELETE` on a `processing` job |
| **409** | `job_not_cancellable` | Cancelling a job that already reached a terminal state | `POST …/cancel` on a `completed` job |
| **401** | `invalid_api_key` | `API_KEY` is set and the request has no valid `X-API-Key` | Missing header on a secured deployment |
| **429** | `rate_limit_exceeded` | Global middleware limiter (100 req/s, burst 10 per IP) | More than 100 req/sec per IP |
| **429** | `system_busy` | Admission control rejected the job: ingestion rate limit | Also carries `Retry-After: 5` |
| **503** | `system_busy` | Admission control rejected the job: concurrent jobs or queue depth | `MAX_CONCURRENT_JOBS` / `QUEUE_DEPTH_REJECT_THRESHOLD` reached |
| **404** | `not_found` | Job ID does not exist or has expired | Job TTL elapsed (24 hours default) |
| **404** | `job_not_found` | `GET /v1/documents/{id}` for an unknown ID | Polling a random ID |
| **400** | `job_not_ready` | Results requested before the job finished | Sub-resources and `/download` on a `pending`/`processing` job |
| **500** | `internal_error` | Server-side error | Unexpected exception in handler |
| **400** | `invalid_path` | Unsafe path supplied (traversal) | `filename: "../../etc/passwd"` |
| **400** | `invalid_webhook_url` | Batch `webhook_url` is not a valid URL | `"webhook_url": "ftp://x"` |
| **400** | `read_error` | Uploaded file could not be read | Truncated multipart body |
| **503** | `system_busy` | Admission control rejected the job: a downstream queue is full | Any worker queue at `QUEUE_DEPTH_REJECT_THRESHOLD` |

Job-level failures are **not** a closed set of codes: when a pipeline stage fails, the
worker's own message is stored verbatim and returned in the job's `error` field (for example
`"docling: unsupported PDF version"` or `"embeddings backend returned 502"`). The table above
lists HTTP-level error codes only.


### Error Response Examples

**400 Bad Request — Invalid file type:**
```json
{
  "error": "invalid_file_type",
  "detail": "File type '.exe' is not supported. Supported types: pdf, docx, txt, pptx, xls, xlsx, csv, json, jpg, jpeg, png, webp, bmp, mp3, wav, m4a, ogg, flac"
}
```

**413 Payload Too Large:**
```json
{
  "error": "file_too_large",
  "detail": "File size 15485760 bytes exceeds limit of 10485760 bytes (10 MB)"
}
```

**429 Rate Limit:**
```json
{
  "error": "rate_limit_exceeded",
  "detail": "Rate limit exceeded: 100 requests per second per IP"
}
```
**Response Headers:**
```
HTTP/1.1 429 Too Many Requests
Retry-After: 1
```

**404 Not Found:**
```json
{
  "error": "not_found",
  "detail": "Job 'job_invalid_id' does not exist or has expired (24h TTL)"
}
```

**500 Internal Error — Job failed at extraction:**
```json
{
  "error": "docling: unsupported PDF version",
  "detail": "Document extraction failed: PDF appears corrupted or uses unsupported compression"
}
```

### Handling Errors in Client Code

**Python example:**
```python
import requests

try:
    response = requests.post(
        "http://localhost:8080/v1/documents/upload",
        files={"file": open("document.pdf", "rb")}
    )
    response.raise_for_status()  # Raises HTTPError for 4xx/5xx
    job_id = response.json()["job_id"]
except requests.exceptions.HTTPError as e:
    error_data = e.response.json()
    print(f"Error: {error_data['error']}")
    print(f"Detail: {error_data['detail']}")
except Exception as e:
    print(f"Unexpected error: {e}")
```

**Bash example (with error handling):**
```bash
response=$(curl -s -w "\n%{http_code}" -X POST http://localhost:8080/v1/documents/upload \
  -F "file=@document.pdf")
http_code=$(echo "$response" | tail -n 1)
body=$(echo "$response" | head -n -1)

if [ "$http_code" = "202" ]; then
    echo "Job created: $(echo "$body" | jq -r '.job_id')"
else
    echo "Error ($http_code): $(echo "$body" | jq -r '.detail')"
    exit 1
fi
```

---

## Example Workflows

### Workflow 1: Process PDF by URL

```bash
# 1. Create job
JOB=$(curl -s -X POST http://localhost:8080/v1/documents/process \
  -H "Content-Type: application/json" \
  -d '{"document_url": "https://example.com/report.pdf"}' | jq -r '.job_id')

echo "Job ID: $JOB"

# 2. Poll for completion (status only — no results here)
while true; do
  RESPONSE=$(curl -s http://localhost:8080/v1/documents/$JOB)
  STATUS=$(echo $RESPONSE | jq -r '.status')
  STEP=$(echo $RESPONSE | jq -r '.current_step')
  if [ "$STATUS" = "completed" ]; then
    echo "Job completed!"
    break
  elif [ "$STATUS" = "failed" ]; then
    echo "Job failed at step: $STEP"
    break
  fi
  echo "Status: $STATUS, current step: $STEP"
  sleep 5
done

# 3. Download results (only after status=completed)
curl -s http://localhost:8080/v1/documents/$JOB/download | jq '.entities'
```

### Workflow 2: Upload File with Results

```bash
# Upload file
RESPONSE=$(curl -s -X POST http://localhost:8080/v1/documents/upload \
  -F "file=@myfile.xlsx" \
  -F "notify_webhook=https://myapp.com/webhook")

JOB=$(echo $RESPONSE | jq -r '.job_id')

# Poll until done (max 90 seconds for spreadsheets)
for i in {1..45}; do
  STATUS_RESP=$(curl -s http://localhost:8080/v1/documents/$JOB)
  STATUS=$(echo $STATUS_RESP | jq -r '.status')
  
  if [ "$STATUS" = "completed" ]; then
    echo "Extraction complete!"
    # Download full results from /download endpoint
    curl -s http://localhost:8080/v1/documents/$JOB/download | jq '.entities'
    exit 0
  fi
  
  sleep 2
done

echo "Timeout waiting for job"
```

---

## Monitoring

### Health Check Endpoint

```bash
curl -s http://localhost:8080/health | jq
```

### Metrics (Prometheus)

Metrics are available at `/metrics` in Prometheus format. Every series carries the
`ia_text_` prefix, which is easy to miss when you copy a dashboard from another service.

Most useful ones:

| Metric | What it tells you |
|---|---|
| `ia_text_jobs_total{status,type}` | Jobs created, by final status and content type |
| `ia_text_jobs_in_progress` | Jobs currently running |
| `ia_text_job_duration_seconds` | End-to-end job duration |
| `ia_text_job_step_duration_seconds` | Duration per pipeline step |
| `ia_text_queue_depth{queue}` | Messages waiting in each queue |
| `ia_text_queue_publish_total{queue}` / `ia_text_queue_consume_total{queue}` | Throughput per queue |
| `ia_text_admission_accepted_total` / `ia_text_admission_rejected_total{reason}` | Admission control decisions |
| `ia_text_http_requests_total{method,endpoint,status}` / `ia_text_http_latency_seconds{method,endpoint}` | HTTP traffic |
| `ia_text_circuit_breaker_state{name}` | State of each external dependency: `0` closed, `1` half-open, `2` open |

---

## Batch Processing

### Create Batch

**Endpoint:** `POST /v1/documents/batch`

**Description:** Create a batch job to process multiple documents in parallel.

**Request Body:**
```json
{
  "documents": [
    {
      "text": "Texto del primer documento",
      "filename": "doc1.txt",
      "metadata": {"author": "user1"}
    },
    {
      "text": "Texto del segundo documento",
      "filename": "doc2.txt",
      "metadata": {"author": "user2"}
    }
  ],
  "profile": "full",
  "max_concurrency": 10,
  "webhook_url": "https://example.com/webhook",
  "webhook_secret": "my-secret"
}
```

**Parameters:**
- `documents` (array, required): List of documents to process (max 100)
- `documents[].text` (string, required): Text content of the document
- `documents[].filename` (string, optional): Original filename
- `documents[].metadata` (object, optional): Custom metadata
- `documents[].profile` (string, optional): Per-document `rag|full`; inherits the batch profile when omitted
- `profile` (string, optional): Batch-level default `rag|full` (default `full`)
- `max_concurrency` (int, optional): Max parallel jobs (1-50, default: 10)
- `webhook_url` (string, optional): Webhook URL for batch completion
- `webhook_secret` (string, optional): Secret for webhook signature

**Response (202 Accepted):**
```json
{
  "batch_id": "batch_abc123",
  "total": 2,
  "jobs": [
    {"id": "job_001", "filename": "doc1.txt", "status": "pending"},
    {"id": "job_002", "filename": "doc2.txt", "status": "pending"}
  ],
  "status_url": "/v1/batches/batch_abc123/status",
  "created_at": "2025-03-16T10:30:00Z"
}
```

**Example:**
```bash
curl -X POST http://localhost:8080/v1/documents/batch \
  -H "Content-Type: application/json" \
  -d '{
    "documents": [
      {"text": "First document text", "filename": "doc1.txt"},
      {"text": "Second document text", "filename": "doc2.txt"}
    ],
    "webhook_url": "https://myapp.com/batch-webhook"
  }'
```

---

### Get Batch Status

**Endpoint:** `GET /v1/batches/{batch_id}/status`

**Description:** Get the status of a batch job.

**Path Parameters:**
- `batch_id` (string, required): The batch ID returned from batch creation.

**Response (200 OK):**
```json
{
  "batch_id": "batch_abc123",
  "status": "completed",
  "total": 2,
  "completed": 2,
  "failed": 0,
  "pending": 0,
  "jobs": [
    {"id": "job_001", "status": "completed"},
    {"id": "job_002", "status": "completed"}
  ],
  "created_at": "2025-03-16T10:30:00Z"
}
```

**Batch Status Values:**
- `running`: Batch is still processing
- `completed`: All jobs completed successfully
- `partial`: Some jobs failed
- `failed`: All jobs failed

**Example:**
```bash
curl http://localhost:8080/v1/batches/batch_abc123/status
```

---

## Streaming (SSE)

### Stream Job Events

**Endpoint:** `GET /v1/jobs/{job_id}/stream`

**Description:** Subscribe to real-time job status updates via Server-Sent Events (SSE). This endpoint streams status changes as they happen, allowing clients to monitor job progress in real-time without polling.

> **Note:** This endpoint uses the `/v1/jobs/` prefix, which differs from other endpoints that use `/v1/documents/`. Both `GET /v1/documents/{job_id}` (polling) and `GET /v1/jobs/{job_id}/stream` (SSE) are valid for monitoring job status.

**Path Parameters:**
- `job_id` (string, required): The job ID returned from job creation (e.g., `job_abc123def456`).

**Query Parameters:**
- None

**Response (200 OK):**
```
Content-Type: text/event-stream
Cache-Control: no-cache
Connection: keep-alive

event: job_created
data: {"job_id":"job_abc123","status":"pending","progress":0,"timestamp":"2025-03-16T10:30:00Z"}

event: job_progress
data: {"job_id":"job_abc123","status":"extracting","progress":10,"timestamp":"2025-03-16T10:30:05Z"}

event: stage.started
data: {"job_id":"job_abc123","timestamp":"2025-03-16T10:30:06Z","metadata":{"stage":"extraction"}}

event: job_progress
data: {"job_id":"job_abc123","status":"embedding","progress":60,"timestamp":"2025-03-16T10:30:15Z"}

event: job_completed
data: {"job_id":"job_abc123","status":"completed","progress":100,"timestamp":"2025-03-16T10:30:35Z"}

: heartbeat

```

**Event Types and Payloads:**

There are **five** event names, not one per status. The status travels *inside* the payload.

| Event | When | Payload |
|-------|------|---------|
| `job_created` | The job was accepted and queued | `{job_id, status:"pending", progress, timestamp}` |
| `job_progress` | A worker reports a status or progress change | `{job_id, status, progress, timestamp, error?, metadata?}` |
| `stage.queued` / `stage.started` / `stage.completed` / `stage.failed` | Per-stage bookkeeping for the pipeline | `{job_id, timestamp, metadata:{stage:"extraction"|"embeddings"|…}}` |
| `job_completed` | The job finished and results are on disk | `{job_id, status:"completed", progress:100, timestamp, metadata?}` |
| `job_failed` | The job failed | `{job_id, status:"failed", progress, timestamp, error, metadata?}` |

- `progress` is an **integer from 0 to 100**, not a 0–1 fraction.
- The payload never includes a download URL; build it yourself as
  `/v1/documents/{job_id}/download` once `status` is `completed`.
- `metadata` is an object and only appears when there is something to say (the stage name on
  `stage.*` events, counts on completion if the worker supplies them).

**Heartbeat:**
The server sends a comment-only message (`: heartbeat\n\n`) every **30 seconds** to keep the connection alive and prevent client timeouts. Clients should ignore heartbeat messages (they're not events).

**Connection Behavior:**
- **Timeout:** Connection closes after **10 minutes** of inactivity (maximum SSE stream duration)
- **Max Connections:** No hard limit; depends on server resources
- **Buffering:** Events are not buffered; if client disconnects, events during disconnection are lost (use polling for reliable delivery)

**Error Handling:**

If the job ID does not exist:
```
HTTP/1.1 404 Not Found

{
  "error": "not_found",
  "detail": "Job 'job_invalid_id' does not exist"
}
```

**Examples:**

**Basic streaming with curl (displays live events):**
```bash
curl -N http://localhost:8080/v1/jobs/job_abc123def456/stream
```

**Streaming with timeout (wait max 5 minutes):**
```bash
curl --max-time 300 -N http://localhost:8080/v1/jobs/job_abc123def456/stream
```

**Streaming in JavaScript/Node.js:**
```javascript
const eventSource = new EventSource('/v1/jobs/job_abc123def456/stream');

eventSource.addEventListener('job_created', (event) => {
  const data = JSON.parse(event.data);
  console.log('Job accepted:', data.job_id);
});

eventSource.addEventListener('job_progress', (event) => {
  const data = JSON.parse(event.data);
  console.log(`${data.status}: ${data.progress}%`);
});

eventSource.addEventListener('job_completed', (event) => {
  const data = JSON.parse(event.data);
  console.log('Job completed:', `/v1/documents/${data.job_id}/download`);
  eventSource.close();
});

eventSource.addEventListener('job_failed', (event) => {
  const data = JSON.parse(event.data);
  console.error('Job failed:', data.error);
  eventSource.close();
});

eventSource.onerror = () => {
  console.error('SSE connection error');
  eventSource.close();
};
```

**Python example using requests-sse:**
```python
import json
from sseclient import SSEClient

def stream_job(job_id):
    url = f'http://localhost:8080/v1/jobs/{job_id}/stream'
    client = SSEClient(url)
    
    try:
        for event in client:
            # Ignore heartbeat comments
            if event.data == ':heartbeat':
                continue
            
            data = json.loads(event.data)
            print(f"Event: {event.event}, Status: {data['status']}")
            
            if event.event == 'job_completed':
                print(f"Results ready at: /v1/documents/{data['job_id']}/download")
                break
            elif event.event == 'job_failed':
                print(f"Job failed: {data['error']}")
                break
    except Exception as e:
        print(f"Connection lost: {e}")

stream_job('job_abc123def456')
```

**Polling vs. Streaming Comparison:**

| Feature | Polling (`GET /v1/documents/{job_id}`) | Streaming (`GET /v1/jobs/{job_id}/stream`) |
|---------|--------------------------------------|------------------------------------------|
| **Real-time updates** | No; requires polling interval | Yes; immediate notification |
| **Network overhead** | High (frequent requests) | Low (single connection) |
| **Event history** | Lost if missed polling window | Lost if client disconnects |
| **Max duration** | Unlimited | 10 minutes |
| **Best for** | Simple cases, slow jobs | Real-time dashboards, monitoring |

**Use polling for:** Long-running jobs where missing an intermediate status is acceptable.  
**Use streaming for:** Real-time progress dashboards, web UI job monitoring.

---

## Webhooks

### Per-Request Webhooks

When creating a job, you can specify a webhook URL to receive notifications when the job completes:

**Request:**
```bash
curl -X POST http://localhost:8080/v1/documents/process \
  -H "Content-Type: application/json" \
  -d '{
    "document_base64": "...",
    "webhook_url": "https://myapp.com/webhook",
    "webhook_secret": "my-secret"
  }'
```

**Webhook Payload:**
```json
{
  "job_id": "job_abc123",
  "status": "completed",
  "completed_at": "2025-03-16T10:35:00Z",
  "results": {
    "text": "...",
    "chunks": [...],
    "entities": {...}
  }
}
```

**Signature Verification:**
If `webhook_secret` is provided, the webhook includes an `X-Signature-256` header:
```
X-Signature-256: sha256=<hmac-hex>
```

Verify with:
```python
import hmac
import hashlib

def verify_signature(payload: bytes, secret: str, signature: str) -> bool:
    expected = 'sha256=' + hmac.new(
        secret.encode(),
        payload,
        hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature)
```

### Batch Webhooks

Batch jobs support webhooks that fire when all jobs in the batch complete:

```bash
curl -X POST http://localhost:8080/v1/documents/batch \
  -H "Content-Type: application/json" \
  -d '{
    "documents": [...],
    "webhook_url": "https://myapp.com/batch-webhook",
    "webhook_secret": "batch-secret"
  }'
```

---

## Compression

### Field-Level Embedding Compression

The `/v1/documents/{job_id}/download` endpoint returns **field-level compression for embeddings by default** using gzip + base64 encoding. This is NOT HTTP-level compression.

**Request (default - field-level compression):**
```bash
curl http://localhost:8080/v1/documents/job_abc123/download
```

**Request (raw - no field compression, opt-out):**
```bash
curl http://localhost:8080/v1/documents/job_abc123/download?compression=raw
```

**Response Fields:**

When compression is enabled (default):

| Field | Type | Description |
|-------|------|-------------|
| `embedding_compressed` | string | Base64-encoded gzip-compressed float32 array (little-endian) |
| `compression` | string | Always `"gzip"` when embeddings are compressed |

When compression is disabled (`?compression=raw`):

| Field | Type | Description |
|-------|------|-------------|
| `embeddings` | array | Plain float32 array (not compressed) |

**Decompression Example (Python):**
```python
import base64, gzip, struct, json, requests

def decompress_embeddings(encoded: str) -> list[float]:
    """Decompress base64-encoded gzip-compressed embeddings to float32 array."""
    compressed = base64.b64decode(encoded)
    raw_bytes = gzip.decompress(compressed)
    count = len(raw_bytes) // 4
    return list(struct.unpack(f'<{count}f', raw_bytes))

# Download results with compressed embeddings
response = requests.get(f'http://localhost:8080/v1/documents/{job_id}/download')
results = response.json()

# Decompress each chunk's embeddings
for chunk in results['chunks']:
    if 'embedding_compressed' in chunk:
        chunk['embeddings'] = decompress_embeddings(chunk['embedding_compressed'])
        del chunk['embedding_compressed']  # Remove compressed version

print(f"Chunk 0 embeddings: {results['chunks'][0]['embeddings']}")
```

**Decompression Example (JavaScript/Node.js):**
```javascript
const zlib = require('zlib');
const Buffer = require('buffer').Buffer;

function decompressEmbeddings(encoded) {
    // Decode base64
    const compressed = Buffer.from(encoded, 'base64');
    
    // Decompress gzip
    const decompressed = zlib.gunzipSync(compressed);
    
    // Parse float32 array (little-endian)
    const count = decompressed.length / 4;
    const embeddings = [];
    for (let i = 0; i < count; i++) {
        embeddings.push(decompressed.readFloatLE(i * 4));
    }
    return embeddings;
}

// Usage
const response = await fetch(`http://localhost:8080/v1/documents/${jobId}/download`);
const results = await response.json();

for (const chunk of results.chunks) {
    if (chunk.embedding_compressed) {
        chunk.embeddings = decompressEmbeddings(chunk.embedding_compressed);
        delete chunk.embedding_compressed;
    }
}
```

**Decompression Example (Go):**
```go
import (
    "bytes"
    "compress/gzip"
    "encoding/base64"
    "encoding/binary"
    "io"
    "math"
)

func decompressEmbeddings(encoded string) ([]float32, error) {
    // Decode base64
    compressed, err := base64.StdEncoding.DecodeString(encoded)
    if err != nil {
        return nil, err
    }
    
    // Create gzip reader
    reader, err := gzip.NewReader(bytes.NewReader(compressed))
    if err != nil {
        return nil, err
    }
    defer reader.Close()
    
    // Read decompressed bytes
    rawBytes, err := io.ReadAll(reader)
    if err != nil {
        return nil, err
    }
    
    // Parse float32 array (little-endian)
    count := len(rawBytes) / 4
    embeddings := make([]float32, count)
    for i := 0; i < count; i++ {
        bits := binary.LittleEndian.Uint32(rawBytes[i*4 : (i+1)*4])
        embeddings[i] = math.Float32frombits(bits)
    }
    return embeddings, nil
}
```

**Benefits:**
- 70-90% reduction in transfer size for large embeddings
- Faster download times  
- Reduced bandwidth costs
- HTTP responses remain cacheable
- Compatible with all HTTP clients (no special decompression required)

**When to Use `compression=raw`:**
- Debugging/testing (easier to inspect raw embeddings)
- High-memory systems where decompression overhead is negligible
- Integration with downstream systems that require pre-decompressed embeddings

---

## Changelog

### 2026-12 — Speaker diarization

- `diarize` is implemented on CPU and GPU: Nemotron 3 Diarization, or pyannote community-1
  with `num_speakers` above 8. New `num_speakers` upload field and `invalid_num_speakers` error.
- `metadata_audio` gains `asr_model`, `diarization_model` and `speakers`; `audio_segments` gain
  `start_offset`, `end_offset` and `speaker`; audio chunks gain `start`, `end` and `speakers`.
- `/transcribe` accepts `word_timestamps` and returns `model`; new `/diarize` contract (§2b).

### 2026-12 — Audio language

- `language` upload field (audio only) and the `invalid_language` error.
- §4c documents language detection and the engine choice: Whisper large-v3-turbo,
  or Qwen3-ASR for Chinese when the GPU overlay is deployed.

### 2026-11 — Documentation sync with the code

- SSE events corrected to the five names the server actually emits (`job_created`,
  `job_progress`, `stage.*`, `job_completed`, `job_failed`); `progress` documented as 0-100.
- Removed fields that never existed (`results_url`, `error_detail`, `detail` in the polling
  response) and statuses that do not exist (`metadata`), added the real ones
  (`transcribing`, `analyzing_image`).
- Supported upload types corrected: no `.flac`, `.webp` or `.bmp`.
- `DELETE /v1/documents/{id}` documented for the first time (200/404/409, not 204).
- Error reference rebuilt from the codes the handlers actually return; job-level failures
  documented as free text instead of an invented taxonomy.
- Prometheus metric names fixed (the `ia_text_` prefix was missing throughout).

### v1.0.0 (2025-03-16)
- Initial API release
- Support for PDF, Excel, CSV, JSON, Word, PowerPoint, images
- Entity extraction (regex + ML)
- Embeddings generation
- Document metadata extraction

---

## Support

For issues or questions:
1. Check server logs: `docker logs textflow-orchestrator`
2. Review worker logs: `docker logs textflow-entities-worker`, etc.
3. Verify Redis/RabbitMQ are healthy: `make infra-status`
4. File an issue: GitHub Issues

