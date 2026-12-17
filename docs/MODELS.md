# textFlow — Model Inventory (canonical source)

> **Fuente de verdad.** Este fichero es la referencia canónica del inventario de
> modelos. Todo modelo requerido por textFlow para operar *air-gapped* aparece
> aquí con adquisición y verificación reproducibles. Si un modelo no figura
> aquí, no debe documentarse como requisito del bundle.

Última revisión: 2026-11-11 · commit de referencia: `b218c9a`.

Regla (§27): `make setup-models` debe producir **todo** el árbol `models/` que
este inventario describe y escribir `models/MANIFEST.txt` (fuente, revision,
sha256). Véase `deploy/docker/download_models.py`.

## Instalación staging (2026-11-04, actualizado post-upstream-break)

`make setup-models` es **interactivo/`--models`**: el usuario elige de un
catálogo de modelos **de fichero local**:

| job | contenido | resultado en staging |
|-----|-----------|----------------------|
| `gliner` | pesos `urchade/gliner_small-v2.1` (~583MB) | `models/gliner-small-v2.1/` plano (assets vendidos en `deploy/models-assets/` + pesos) y `models/deberta-v3-small/` |
| `whisper` | `dropbox-dash/faster-whisper-large-v3-turbo` (~1.6GB) | `models/whisper/models--dropbox-dash--...` con shards CAS resueltos |
| `qwen-asr` | `Qwen/Qwen3-ASR-1.7B` (~4.7GB) + `Qwen/Qwen3-ForcedAligner-0.6B` (~1.8GB), revisión fijada | `models/qwen3-asr-1.7b/` y `models/qwen3-forcedaligner-0.6b/` planos (sin caché HF) |
| `nemotron` | `nvidia/Nemotron-3-Diarization` (~400MB, solo los pesos de Transformers), revisión fijada | `models/nemotron-3-diarization/` plano (sin caché HF) |
| `pyannote` | `pyannote/speaker-diarization-community-1` (~33MB), revisión fijada; acceso restringido: exige `HF_TOKEN` | `models/pyannote-community-1/` plano (sin caché HF) |
| `docling` | artefactos de la imagen docling-serve (~900MB) | `models/docling/` |

**Excluidos del catálogo** — los modelos que se resuelven por endpoint
(embeddings/LLM/vision, p. ej. bge-m3, MiniCPM, un LLM qwen) NO se descargan aquí:
el usuario los provee vía `EMBEDDINGS_MODEL` / `INFERENCE_MODEL` / `VISION_*`
en el `.env`. Este repo no fija presets: agnóstico a Ollama/vLLM/OpenAI-compat.

Adquisición: las descargas HF corren en contenedor `python:3.10-slim`
(`huggingface_hub==2.1.1` pineado) — el host solo necesita docker + python3.
Los archivos pequeños (config/tokenizer de GLiNER, `special_tokens_map.json`
de deberta) están **vendorizados en-repo** (`deploy/models-assets/`,
SHA256SUMS) porque los repos upstream los perdieron en 2026 (404 en
`resolve/main`). huggingface_hub 2.x usa **CAS compartido**:
`hub/blobs/<shard>/` con symlinks — copiar dirs sueltos rompe los enlaces;
el ensamblador trae cada shard colgado (`seed_whisper`).

Aviso conocido del inventario: los checks estrictos del script antiguo
(`download_models_offline.py`) reportaban warnings de integridad falsos por
el mismo motivo — el nuevo catálogo valida contra lo que upstream sirve.

## Volumen compartido `models-data`

`make setup-models` deja el staging en `models/` (host) + `MANIFEST.txt`. En el host
de despliegue, `make models-sync` copia ese árbol al volumen Docker `models-data`
(servicio one-shot `models-sync`, perfil `models`). Los servicios montan
`models-data:/models:ro` y seleccionan su subdirectorio por env:

| Consumidor | Env | Subdirectorio |
|---|---|---|
| entities-worker | `HF_HOME` / `GLINER_MODEL_PATH` | `huggingface_cache/`, `gliner-small-v2.1/` |
| whisper | `MODEL_PATH` | `whisper/` |
| qwen-asr (GPU) | `ASR_MODEL_PATH` / `ALIGNER_MODEL_PATH` | `qwen3-asr-1.7b/`, `qwen3-forcedaligner-0.6b/` |
| nemotron | `MODEL_PATH` | `nemotron-3-diarization/` |
| pyannote | `MODEL_PATH` | `pyannote-community-1/` |
| docling (CPU) | `DOCLING_SERVE_ARTIFACTS_PATH` | `docling/` |
| vllm-minicpm (GPU) | path del comando `vllm serve` | `minicpm-v-4.5/` |

`MODELS_PATH` solo interviene en `make models-sync` (staging → volumen); ya no se
monta en los servicios. `make models-verify` lista tamaños y el manifiesto. Para
modelos obsoletos, recrear el volumen: `docker volume rm docker_models-data`
(proyecto por defecto `docker`) y repetir `make models-sync`.

## Tabla canónica

| # | Componente | Runtime / Servicio | Modelo | Fuente | Ruta local (host) | Ruta montada (contenedor) | Obligatorio | GPU |
|---|------------|-------------------|--------|--------|-------------------|---------------------------|-------------|-----|
| 1 | Embeddings | `embeddings-worker` (Python) | `BAAI/bge-m3` (remoto) | Backend OpenAI-compat `POST /v1/embeddings` | — (sin modelo local) | — | Sí (`EMBEDDINGS_BASE_URL`) | opcional en el backend |
| 2 | NER | `entities-worker` (Python) | `urchade/gliner_small-v2.1` | Hugging Face `urchade/gliner_small-v2.1` | `models/huggingface_cache/hub/models--urchade--gliner_small-v2.1/snapshots/<rev>/` | `/models` (`HF_HUB_OFFLINE=1`) | Sí | opcional (`ENTITIES_DEVICE=cpu\|cuda`) |
| 3 | NER backbone | `entities-worker` (GLiNER) | `microsoft/deberta-v3-small` | Hugging Face `microsoft/deberta-v3-small` | `models/huggingface_cache/hub/models--microsoft--deberta-v3-small/snapshots/<rev>/` | `/models` (`GLINER_BACKBONE_PATH=/models/...`) | Sí | opcional |
| 4 | ASR | `whisper` (`deploy/docker/whisper`) | `large-v3-turbo` | Hugging Face `dropbox-dash/faster-whisper-large-v3-turbo` | `models/whisper/models--dropbox-dash--faster-whisper-large-v3-turbo/snapshots/<rev>/` | `/models/whisper` (`MODEL_PATH=/models/whisper`, `MODEL_SIZE=$WHISPER_MODEL`) | solo si audio | opcional (overlay GPU: `DEVICE=cuda`, `COMPUTE_TYPE=int8`) |
| 4b | ASR chino | `qwen-asr` (`deploy/docker/qwen-asr`) | `Qwen3-ASR-1.7B` + `Qwen3-ForcedAligner-0.6B` | Hugging Face `Qwen/Qwen3-ASR-1.7B@7278e1e`, `Qwen/Qwen3-ForcedAligner-0.6B@c7cbfc2` | `models/qwen3-asr-1.7b/`, `models/qwen3-forcedaligner-0.6b/` | `/models/qwen3-asr-1.7b`, `/models/qwen3-forcedaligner-0.6b` (`ASR_MODEL_PATH`, `ALIGNER_MODEL_PATH`) | solo si audio en chino | obligatoria (solo overlay GPU) |
| 4c | Diarización | `nemotron` (`deploy/docker/nemotron`) | `Nemotron-3-Diarization` | Hugging Face `nvidia/Nemotron-3-Diarization@52a4326` | `models/nemotron-3-diarization/` | `/models/nemotron-3-diarization` (`MODEL_PATH`) | solo si audio con `diarize=true` | opcional (overlay GPU: `DEVICE=cuda`) |
| 4d | Diarización, más de 8 hablantes | `pyannote` (`deploy/docker/pyannote`) | `speaker-diarization-community-1` | Hugging Face `pyannote/speaker-diarization-community-1@3533c8c` (acceso restringido) | `models/pyannote-community-1/` | `/models/pyannote-community-1` (`MODEL_PATH`) | solo si `num_speakers` > 8 | opcional (overlay GPU: `DEVICE=cuda`) |
| 5 | PDF extraction | `docling-serve` | Docling artifacts (layout, table, OCR) | Docling `docling-tools models download` | `models/docling/` (volúmenes por artefacto) | `models-data:/models` (`DOCLING_SERVE_ARTIFACTS_PATH=/models/docling`) | si PDF | ver GPU |
| 5b | Docling image | `docling` (Docker) | `quay.io/docling-project/docling-serve:cu128-0.12.0` | quay.io | `dist/images/docling-serve-cu128-0.12.0.tar.gz` | — | si PDF + GPU | CUDA 12.8 |
| 5c | Docling image (CPU) | `docling` (Docker) | `quay.io/docling-project/docling-serve:latest` | quay.io | `dist/images/docling-serve-latest.tar.gz` + `models/docling/` mount | `models-data:/models:ro` (`DOCLING_SERVE_ARTIFACTS_PATH=/models/docling`) | si PDF + CPU | — |
| 6 | Image analysis | `image-analyzer` (`deploy/docker/image-analyzer`) | modelo vision OCR + modelo descripción | `OCR_BASE_URL`/`OCR_MODEL` y `IMAGE_BASE_URL`/`IMAGE_MODEL` (OpenAI-compat) | — (externo) | — | solo si imagen | sí (vía backend) |
| 7 | Inference (hechos) | `inference-worker` | modelo instruct del backend | `INFERENCE_BASE_URL` + `INFERENCE_MODEL` (OpenAI-compat) | — (externo) | — | opcional (`features=["inferences"]`) | sí (vía backend) |

Notas:

- (4) `large-v3-turbo` es el default (`.env.example:WHISPER_MODEL=dropbox-dash/faster-whisper-large-v3-turbo`).
  Se usa el repo explícito: el alias `large-v3-turbo` de faster-whisper 1.2.1
  apunta a `mobiuslabsgmbh/faster-whisper-large-v3-turbo`, que hoy redirige a
  `dropbox-dash`. Otros modelos son intercambiables con `WHISPER_MODEL` si están
  descargados en `models/whisper/`; el catálogo ya no descarga `large-v2`, pero
  un staging anterior que lo tenga sigue sirviendo con `WHISPER_MODEL=large-v2`.
- (4b) Qwen3-ASR transcribe el chino (`zh`, `yue`) cuando hay GPU. Solo se
  despliega con `docker-compose.gpu.yml`, que define el servicio y pasa
  `QWEN_URLS` al audio-worker; sin ese overlay, el chino lo transcribe whisper.
  Los dos repos se descargan con revisión fijada directamente a `models/<dir>/`,
  sin caché HF (una sola copia en staging y en el volumen).
- (4c)(4d) Diarización con `diarize=true`: Nemotron por defecto (hasta 8
  hablantes) y pyannote con `num_speakers` > 8. Están en el compose base (CPU)
  y el overlay GPU los pasa a CUDA. Sin `NEMOTRON_URLS` o `PYANNOTE_URLS` en el
  audio-worker, los trabajos que los necesitan fallan. pyannote tiene
  acceso restringido en Hugging Face: acepta sus condiciones con una cuenta y
  descarga con `HF_TOKEN=<token de lectura> MODELS=pyannote make setup-models`.
  Sin token, el descargador falla antes de bajar nada (también con `MODELS=all`).
- (5) Dual Docling: **CPU** → artifacts externos
  `models/docling/` montados (`HF_HUB_OFFLINE=1`); **GPU** → imagen CUDA
  `cu128-0.12.0` self-contained (no requiere `models/docling/`). No documentar
  `models/docling/` como requisito si la instalación usa GPU-only.
- (6)(7) Image-analyzer e inference-worker son **consumidores** de un runtime
  LLM externo al bundle textFlow. Para air-gapped provisionar el runtime +
  el modelo por separado (§18–19). Si el backend es Ollama: `ollama pull`,
  `ollama export` / `ollama cp`, `import` offline.

## Ficha por modelo

### 1. BAAI/bge-m3 (remoto)

- Ya **no** se monta en `embeddings-worker` ni en `completion-worker`.
- Backend: servicio OpenAI-compatible `POST /v1/embeddings` en `EMBEDDINGS_BASE_URL` con `EMBEDDINGS_MODEL` — **sin default en el contract agnóstico**: tú proves el modelo (p.ej. `BAAI/bge-m3`, 1024 dims; u `nomic-embed-text` en Ollama, 768 dims).
- Air-gapped: empaquetar y desplegar el serving (vLLM/TEI) por separado; el bundle de textFlow solo contiene la configuración.
- Validación: contract check contra `EMBEDDINGS_DIMENSION` (`.env`) — el doctor comprueba que la respuesta real del endpoint coincide con la dimensión declarada (no fija 1024).

### 2. urchade/gliner_small-v2.1

- Repositorio: `https://huggingface.co/urchade/gliner_small-v2.1`.
- Archivos mínimos: `config.json`, `gliner_config.json`, `tokenizer_config.json`,
  `special_tokens_map.json`, (`spm.model` ∨ `tokenizer.json` ∨ `vocab.txt`),
  (`model.safetensors` ∨ `pytorch_model.bin`).
- Descarga/validación/consumidor análogos a (1) (`GLiNER.from_pretrained`, `entities-worker`).

### 3. microsoft/deberta-v3-small (backbone GLiNER)

- Repositorio: `https://huggingface.co/microsoft/deberta-v3-small`.
- Archivos mínimos: `config.json`, `tokenizer_config.json`, `special_tokens_map.json`,
  (`spm.model` ∨ `tokenizer.json`), (`model.safetensors` ∨ `pytorch_model.bin`).
- Ruta: `models/huggingface_cache/hub/models--microsoft--deberta-v3-small/...`.
- Env: `GLINER_BACKBONE_PATH` / `DEBERTA_MODEL_PATH` → `/models/...` (contenedor). Mapear a la snapshot real o usar `hf_transfer` del `HF_HOME`.
- Descarga: catálogo `gliner` del `make setup-models` (`deploy/docker/download_models.py`).
- Consumidor: `entities-worker` (GLiNER backbone); no documentar `models/deberta-v3-small/` como layout independiente si se usa el cache hub.

### 4. dropbox-dash/faster-whisper-large-v3-turbo

- Fuente: `https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo` (CTranslate2).
- Archivos mínimos: `config.json`, `model.bin`, `preprocessor_config.json`, `tokenizer.json`, `vocabulary.json`.
- Ruta host: `models/whisper/models--dropbox-dash--faster-whisper-large-v3-turbo/...` (layout hub de faster-whisper).
- Montaje Compose `deploy/docker/docker-compose.yml:whisper`: `models-data:/models:ro` con `MODEL_PATH=/models/whisper`, `MODEL_SIZE=${WHISPER_MODEL}`.
- Env: `WHISPER_MODEL`, `WHISPER_DEVICE=cpu`, `WHISPER_COMPUTE_TYPE=int8`. El overlay GPU fija `DEVICE=cuda` y mantiene `int8`.
- Imagen: CPU por defecto; el overlay GPU la construye con `CUDA=true` (añade cuBLAS 12.8, `requirements-cuda.txt`). Las dos variantes comparten etiqueta: al pasar de CPU a GPU hay que reconstruir `whisper`.
- Endpoints: `POST /detect-language`, `POST /transcribe`, `GET /health`.
- Descarga: catálogo `whisper` del `make setup-models`.
- Validación: `WhisperModel("dropbox-dash/faster-whisper-large-v3-turbo", download_root="models/whisper", local_files_only=True)` offline; `curl -f http://localhost:8080/health`.

### 4b. Qwen/Qwen3-ASR-1.7B + Qwen/Qwen3-ForcedAligner-0.6B

- Fuente: `https://huggingface.co/Qwen/Qwen3-ASR-1.7B` (revisión `7278e1e`) y `https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B` (revisión `c7cbfc2`).
- Ruta host: `models/qwen3-asr-1.7b/` y `models/qwen3-forcedaligner-0.6b/` (snapshot plano).
- Montaje `deploy/docker/docker-compose.gpu.yml:qwen-asr`: `models-data:/models:ro` con `ASR_MODEL_PATH=/models/qwen3-asr-1.7b` y `ALIGNER_MODEL_PATH=/models/qwen3-forcedaligner-0.6b`.
- Env del servicio: `DEVICE=cuda`, `DTYPE=bfloat16`, `CHUNK_SECONDS=30` (trozos de 30 s: con trozos largos el modelo puede entrar en bucle y perder texto). Env del audio-worker: `QWEN_URLS`, `QWEN_TIMEOUT`, `QWEN_MAX_RETRIES`.
- Endpoints: `POST /transcribe` (mismo contrato que whisper), `GET /health`.
- Descarga: catálogo `qwen-asr` del `make setup-models` (arrastra el alineador).
- Validación: `curl -f http://localhost:8080/health` dentro de la red `backend`; un audio en chino debe registrar `Transcribing … in zh with qwen` en el audio-worker.

### 4c. nvidia/Nemotron-3-Diarization

- Fuente: `https://huggingface.co/nvidia/Nemotron-3-Diarization` (revisión `52a4326`; licencia OpenMDW-1.1).
- Archivos: `config.json`, `model.safetensors`, `processor_config.json` (el repo trae además un `.nemo` y un `.gguf` que no se bajan).
- Ruta host: `models/nemotron-3-diarization/` (snapshot plano).
- Montaje `deploy/docker/docker-compose.yml:nemotron`: `models-data:/models:ro` con `MODEL_PATH=/models/nemotron-3-diarization`.
- Imagen: CPU por defecto; el overlay GPU la construye con `CUDA=true` (torch cu128). Las dos variantes comparten etiqueta: al cambiar, reconstruye `nemotron`.
- Env del servicio: `DEVICE=cpu` (`cuda` en el overlay GPU), `DTYPE=float32`, `THRESHOLD=0.5`. Env del audio-worker: `NEMOTRON_URLS`, `NEMOTRON_TIMEOUT`, `NEMOTRON_MAX_RETRIES`.
- Límite: hasta 8 hablantes; por encima, el audio-worker usa pyannote (con `num_speakers`).
- Endpoints: `POST /diarize`, `GET /health`.
- Descarga: catálogo `nemotron` del `make setup-models`.
- Validación: `curl -f http://localhost:8080/health` dentro de la red `backend`; un audio con `diarize=true` debe registrar `Diarizing … with nemotron` en el audio-worker.

### 4d. pyannote/speaker-diarization-community-1

- Fuente: `https://huggingface.co/pyannote/speaker-diarization-community-1` (revisión `3533c8c`; licencia CC-BY-4.0; acceso restringido: hay que aceptar sus condiciones con una cuenta de Hugging Face).
- Archivos: `config.yaml`, `segmentation/pytorch_model.bin`, `embedding/pytorch_model.bin`, `plda/plda.npz`, `plda/xvec_transform.npz`.
- Ruta host: `models/pyannote-community-1/` (snapshot plano).
- Montaje `deploy/docker/docker-compose.yml:pyannote`: `models-data:/models:ro` con `MODEL_PATH=/models/pyannote-community-1`.
- Imagen: CPU por defecto; el overlay GPU la construye con `CUDA=true` (torch y torchaudio cu128). Al cambiar, reconstruye `pyannote`.
- Env del servicio: `DEVICE=cpu` (`cuda` en el overlay GPU) (`PYANNOTE_METRICS_ENABLED=0` en la imagen: sin telemetría). Env del audio-worker: `PYANNOTE_URLS`, `PYANNOTE_TIMEOUT`, `PYANNOTE_MAX_RETRIES`.
- Endpoints: `POST /diarize` (con `num_speakers` opcional), `GET /health`.
- Descarga: catálogo `pyannote` del `make setup-models`, con `HF_TOKEN` en el entorno (el contenedor de descarga lo recibe con `-e HF_TOKEN`, sin el valor en la línea de órdenes).
- Validación: `curl -f http://localhost:8080/health` dentro de la red `backend`; un audio con `diarize=true` y `num_speakers=9` o más debe registrar `Diarizing … with pyannote`.

### 5. Docling artifacts + imágenes

- Fuente: Docling official `docling-tools models download` o imagen CUDA bundled.
- CPU path: `deploy/scripts/extract_docling.sh` (catálogo `docling`) hace `docker create` + `docker cp ...:/opt/app-root/src/.cache/docling/models → models/docling/` (snapshot del contenido de la imagen de referencia). `docker-compose.yml:docling` monta `models-data:/models:ro` y fija `DOCLING_SERVE_ARTIFACTS_PATH=/models/docling`.
- GPU path: `docker-compose.gpu.yml:docling` fija `image: quay.io/docling-project/docling-serve:cu128-0.12.0` (`runtime: nvidia`, `DOCLING_DEVICE=cuda`). No requiere `models/docling/`.
- Validación: `curl -f http://localhost:5001/openapi.json` + E2E `bin/client -i file.pdf -o out.json` (CPU y GPU deben producir mismo `text`, distinto `pages/sec`).
- No documentar `models/docling/` si la instalação es GPU-only (§10). La documentación debe coincidir exactamente con el Compose usado.

### 6. Image-analyzer (vision LLM)

- Servicio: `deploy/docker/image-analyzer` (FastAPI `POST /analyze` OCR + `POST /describe` descripción).
- Env: `OCR_BASE_URL`/`OCR_MODEL` para OCR y `IMAGE_BASE_URL`/`IMAGE_MODEL` para descripción (si faltan, la descripción usa el backend OCR), `MAX_IMAGE_DIM`, `CACHE_TTL_SECONDS`.
- Este LLM es **externo a `models/` de textFlow** (fase A decisión: *externo al bundle*).
- Air-gapped: provisionar por separado:
  - **Ollama** (recomendado doc §18): en máquina online `ollama pull <model>`, exportar `ollama export` / copiar `~/.ollama/models` al bundle (configurar `OLLAMA_MODELS`), en target `ollama import` / copia. Documentar instalación Ollama, `pull`, `export/transfer`, `import`.
  - **vLLM** (prod): empaquetar imagen vLLM + weights del modelo vision; desplegar con `vllm serve`.

### 7. Inference LLM (hechos)

- Servicio: `cmd/inference-worker` consume runtime OpenAI-compatible (`INFERENCE_BASE_URL`, `INFERENCE_MODEL`, `INFERENCE_LLM_TIMEOUT`, `INFERENCE_MAX_CONCURRENCY`, `INFERENCE_WORKER_REPLICAS`).
- Air-gapped igual que (6): externo, no en `models/`. Documentar `vLLM` vs `Ollama` por separado y cómo provisionar cada uno offline. Es *externo al bundle*.

### 8. openbmb/MiniCPM-V-4_5 (vision OCR)

- Repositorio: `https://huggingface.co/openbmb/MiniCPM-V-4_5`.
- Ruta host / montaje: `models/minicpm-v-4.5/` dentro de `models-data` → `vllm-minicpm` monta `models-data:/models:ro` y sirve `/models/minicpm-v-4.5` (`deploy/docker/docker-compose.gpu.yml`).
- Formato: snapshot HF plano (no cache hub): `config.json`, `tokenizer.json`, `tokenizer_config.json`, `preprocessor_config.json`, `model.safetensors.index.json`, shards `model-00001..00004-of-00004.safetensors` (4 shards, ~17.4 GB, BF16 ≈ 8.7B params, verificado en el repo HF). Existen variantes AWQ cuantizadas de la comunidad como alternativa con menos VRAM; el bundle usa la BF16 original.
- Descarga: `hf download openbmb/MiniCPM-V-4_5 --local-dir models/minicpm-v-4.5/` (o `huggingface-cli download` en máquinas sin `hf`), desde la máquina online de preparación.
- MiniCPM es endpoint-resolved (VISION_LLM backend) y NO está en el catálogo de staging; para el overlay GPU se baja aparte con `hf download openbmb/MiniCPM-V-4_5 --local-dir models/minicpm-v-4.5/`.
- Serving **prod (GPU)**: `vllm/vllm-openai:0.10.2` (pin validado en §21, soporte MiniCPMV >= v0.10.2) vía `docker compose -f deploy/docker/docker-compose.yml -f deploy/docker/docker-compose.gpu.yml up -d vllm-minicpm`; el backend OpenAI-compatible queda en `http://vllm-minicpm:8000/v1`.
- Serving **dev/benchmark (sin GPU)**: cualquier servidor OpenAI-compatible accesible desde el host, p. ej. Ollama con `minicpm-v4.5:latest` (`ollama pull minicpm-v4.5`); en `.env`: `VISION_LLM_BASE_URL=http://host.docker.internal:11434`, `VISION_LLM_MODEL=minicpm-v4.5:latest`.
- Consumidor: `vision-ocr` (`deploy/docker/vision-ocr`, `POST /transcribe`) vía `VISION_LLM_BASE_URL`/`VISION_LLM_MODEL`. `critical: False` hasta validar VRAM/latencia en serving real; en dev el modelo vive fuera del bundle (passthrough a un backend externo).

## Procedimientos canónicos

### Online prep machine

```bash
# 0. Requisitos host: Docker, bash, curl, python3, espacio (~12GB esenciales)
make setup-models
# → deploy/docker/download_models.py (catálogo elegible: gliner, whisper, qwen-asr, nemotron, pyannote, docling)
#   descargas HF en contenedor python:3.10-slim (host no necesita pip)
#   gliner arma dirs planos con assets vendidos; whisper seed con shards CAS
#   Manifiesto: models/MANIFEST.txt (ruta relativa + sha256)
#   Los endpoint-resolved NO se descargan (el usuario los provee vía .env)

# Host de despliegue: cargar el staging en el volumen compartido
make models-sync
make models-verify
```

### Verificación offline (§16)

```bash
docker run --network=none entities-worker            # falla si GLiNER/DeBERTa no están
python -c "from faster_whisper import WhisperModel; WhisperModel('dropbox-dash/faster-whisper-large-v3-turbo', download_root='models/whisper', local_files_only=True)"
curl -f http://localhost:5001/model/list  # Docling artifacts
```

### Bundle

`make package` produce `dist/` (`images/*.tar.gz`, `models.tar.gz`, `config/`, `install.sh`, `lib.sh`, `MANIFEST.txt` con commit, timestamp, Docker version, imágenes+digests, models sha256, tamaño). Ver `deploy/package/package.sh:EXTERNAL_IMAGES` derivado de `docker compose config` (no duplicar `rabbitmq:3.12`).

## Referencias

- Docling GPU/deployment: https://docling-project.github.io/docling/usage/gpu/ y `/usage/api_server/deployment/`
- Docling model prefetch / offline: el catálogo `docling` de `make setup-models` (extrae desde la imagen via `deploy/scripts/extract_docling.sh`)
- Faster-Whisper offline: `WhisperModel(path, local_files_only=True)` + `MODEL_PATH=/models/whisper`
