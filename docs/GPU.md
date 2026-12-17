# textFlow — GPU Guide

> Prerrequisito: lee `docs/MODELS.md` para el inventario de modelos y
> `docs/AIRGAPPED_DEPLOYMENT.md` para el flujo de bundle.

## Dos caminos (elegir uno)

### Camino estándar — NVIDIA Container Toolkit

Recomendado para instalaciones nuevas.

```bash
nvidia-smi                          # driver visible
docker info | grep -i runtime       # runtime nvidia registrado
docker run --rm --gpus all nvidia/cuda:12.8.0-base-ubuntu22.04 nvidia-smi
```

Compose:

```bash
docker compose -f deploy/docker/docker-compose.yml \
               -f deploy/docker/docker-compose.gpu.yml up -d
```

`docker-compose.gpu.yml` activa `runtime: nvidia` + `DOCLING_DEVICE=cuda`
en el servicio `docling` y `*_DEVICE=cuda` en workers que lo soportan,
construye `whisper`, `nemotron` y `pyannote` con CUDA y añade el servicio `qwen-asr`.

### Camino host-specific — workaround nvidia-uvm en este host

`deploy/docker/docker-compose.yml` (cabecera `x-gpu-devices`) contiene un
workaround que bind-mounts los device nodes (`/dev/nvidia0:/dev/nvidia0`,
`nvidiactl`, `nvidia-modeset`, `nvidia-uvm`, `nvidia-uvm-tools`) y
`/usr/bin/nvidia-smi` porque `nvidia-container-toolkit` mapea `nvidia-uvm`
al major equivocado (511 = nvswitch, el kernel espera 510). Cuando un
servicio ya declara `volumes:`, un YAML merge `<<` silenciosamente pierde
`libcuda.so.1` — las entradas deben listar el volumen explícitamente.

Marcado en el Compose como *Host-specific NVIDIA workaround*. **No copiarlo**
como instalación genérica.

Prueba:

```bash
docker run --rm -v /dev/nvidiactl:/dev/nvidiactl:rw \
  --device /dev/nvidia0 nvidia/cuda:12.8.0-base-ubuntu22.04 nvidia-smi
```

## Docling y GPU

### Configuración actual

- `DOCLING_DEVICE=${DOCLING_DEVICE:-cpu}` (`deploy/docker/docker-compose.yml:docling` + `.env.example:DOCLING_DEVICE=auto` → CPU por defecto).
- `DOCLING_NUM_THREADS=${DOCLING_NUM_THREADS:-4}`.
- En `docker-compose.gpu.yml`: `DOCLING_DEVICE=cuda`, `NVIDIA_VISIBLE_DEVICES=0`, e
  **imagen** `quay.io/docling-project/docling-serve:cu128-0.12.0` (pin, no `latest`).

`DOCLING_DEVICE=cuda` **solo** funciona si la imagen contiene PyTorch/CUDA
compatible y Docker expone la GPU (test anterior).

Cuando la versión fijada de Docling publique nuevos knobs (`DOCLING_PERF_PAGE_BATCH_SIZE`,
`DOCLING_PERF_ELEMENTS_BATCH_SIZE`, etc.) se documentarán aquí. Ver
[Docling Serve deployment](https://docling-project.github.io/docling/usage/api_server/deployment/)
y [Docling GPU](https://docling-project.github.io/docling/usage/gpu/).

### Benchmark recomendado (antes de abrir el repo)

Corpus representativo, mismo contenido en CPU vs CUDA:

- `page_batch: 4 / 8 / 16 / 32 / 64`
- `EXTRACTION_CONCURRENCY: 1 / 2 / 4 / 5`
- Medir: `pages/sec`, `queue time`, `conversion time`, `P50`, `P95`,
  `GPU utilization`, `VRAM`, `CPU utilization`.
- Objetivo: `throughput ↑`, `P95` estable, sin OOM, misma calidad.

El `extraction-worker` controla `EXTRACTION_CONCURRENCY` (cuántos Doclings en
paralelo); Docling controla su page batching interno — dos niveles distintos.

## Otros workers y GPU

### Embeddings

- `EMBEDDINGS_DEVICE=cuda`, `EMBEDDING_BATCH_SIZE_GPU` — no fijar el óptimo sin
  benchmark en el hardware objetivo (`32/64/96/128`, medir `chunks/sec`,
  `tokens/sec`, `P50/P95`, VRAM).

### Entities (GLiNER)

- `ENTITIES_DEVICE=cuda`, `GLINER_BATCH_SIZE` — independiente de `EXTRACTION_CONCURRENCY`.

### Audio (whisper, Qwen3-ASR y diarización)

- `whisper`: el overlay construye la imagen con `CUDA=true` (cuBLAS 12.8) y fija
  `DEVICE=cuda`; `COMPUTE_TYPE=int8` también en GPU. CPU y GPU comparten la
  etiqueta de imagen: al pasar de una a otra, reconstruye `whisper`.
- `qwen-asr` (solo en el overlay): Qwen3-ASR-1.7B + alineador en `bfloat16`.
  El audio-worker le manda el chino (`zh`, `yue`); el resto de idiomas va a whisper.
- `nemotron` y `pyannote`: diarización con `diarize=true`, Nemotron 3 en `float32`
  y pyannote solo con `num_speakers` > 8. Corren a la vez que la transcripción.
  Como whisper, el overlay los construye con `CUDA=true` (torch cu128) y fija
  `DEVICE=cuda`; sin él corren en CPU. CPU y GPU comparten etiqueta de imagen:
  al cambiar, reconstruye.

Medido en una L40:

| Servicio | Memoria de GPU | Velocidad |
|---|---|---|
| `whisper` (large-v3-turbo, `int8`) | 1,3-1,5 GB | RTF ≈ 0,02 (1 h de audio en 1 min 26 s) |
| `qwen-asr` (`bfloat16`, trozos de 30 s) | 6,9 GB con 60 s de audio; hasta 12,3 GB con 1 h | RTF ≈ 0,03 (1 h en 1 min 43 s) |
| `nemotron` (`float32`) | 1,0 GB con 1 h | RTF ≈ 0,0014 (1 h en 5 s) |
| `pyannote` | 2,5 GB con 1 h | RTF ≈ 0,01 (1 h en 37 s) |

En las pruebas, la salida en GPU coincide con la de CPU (castellano con whisper y chino con Qwen).

## Reparto de la memoria de la GPU

`vllm-minicpm` arranca con `--gpu-memory-utilization 0.85`: reserva al
arrancar el 85 % de la memoria total, la use o no. En una L40 (48 GB) deja
unos 7 GB para el resto, que no bastan para los servicios de audio: `whisper` y
`qwen-asr` ocupan 8,2 GB tras 60 s de audio (más con audios largos), y
`nemotron` y `pyannote` suman unos 3,5 GB:

- si vLLM arranca antes, los servicios de audio se quedan sin memoria al cargar o en mitad de un audio;
- si arrancan antes los servicios de audio, vLLM falla al arrancar porque no encuentra libre esa fracción.

Opciones: bajar `--gpu-memory-utilization` (0,6 en una L40 deja unos 19 GB,
a costa de caché de vLLM), dedicar otra GPU a vLLM (`CUDA_VISIBLE_DEVICES`) o
no desplegar `vllm-minicpm` y apuntar `VISION_LLM_BASE_URL` a otro backend.

### Multimodal e inference LLM

- `image-analyzer` y `inference-worker` son clientes de un runtime LLM externo
  al bundle (Ollama/vLLM). Para air-gapped, provisionar runtime + modelo
  vision/instruct por separado (`docs/MODELS.md` §6–7).

## Troubleshooting

- `nvidia-smi` no visible → driver no instalado / `nvidia-container-toolkit` no configurado.
- `CUDA unknown error` → es el workaround `nvidia-uvm` — usa el Compose montado explícitamente, no `--gpus` CDI.
- `OSError: CUDA not available` en Docling/health → `DOCLING_DEVICE` quedó en `cpu`.
- OOM en Docling/workers → baja `DOCLING_PERF_PAGE_BATCH_SIZE` o `EXTRACTION_CONCURRENCY`.
- vLLM no arranca o `qwen-asr`, `nemotron` o `pyannote` se quedan sin memoria → ver «Reparto de la memoria de la GPU».

## Referencias

- Docling GPU/deployment/offline: https://docling-project.github.io/docling/usage/gpu/
- Faster-Whisper offline: `faster_whisper.WhisperModel(path, local_files_only=True)`
