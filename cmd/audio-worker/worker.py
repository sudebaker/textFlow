import asyncio
import json
import os
from functools import partial
from typing import Any, Dict, Optional, Tuple

import aio_pika
from diarization import DiarizationFlow
from segment_chunker import SegmentChunker, segment_offsets
from speakers import speaker_stats, split_by_speaker
from transcription import TranscriptionFlow

from pkg.audio_client.client import DiarizationClientPool, TranscriptionClientPool
from pkg.audio_client.models import DiarizationResult, TranscriptionResult
from pkg.worker_common.artifact_store import STORE
from pkg.worker_common.async_base import BaseAsyncWorker
from pkg.worker_common.inference_dispatch import (
    INFERENCES_QUEUE,
    INFERENCES_TTL_SECONDS,
    dispatch_inference_chunks,
    inference_counter_key,
    skip_empty_inference_stage,
)
from pkg.worker_common.job_keys import set_job_key
from pkg.worker_common.pipeline_config import PipelineDefinition
from pkg.worker_common.security import validate_upload_path

QUEUE_NAME = os.getenv("AUDIO_QUEUE", "audio")
METRICS_PORT = int(os.getenv("METRICS_PORT", "8005"))
MAX_AUDIO_SIZE_MB = int(os.getenv("MAX_AUDIO_SIZE_MB", "500"))
AUDIO_CHUNK_MAX_CHARS = int(os.getenv("AUDIO_CHUNK_MAX_CHARS", "1500"))
UPLOAD_PATH = os.getenv("UPLOAD_PATH", "/app/data/uploads")


class AudioWorker(BaseAsyncWorker):
    def __init__(self):
        super().__init__(
            worker_name="audio-worker",
            queue_name=QUEUE_NAME,
            metrics_port=METRICS_PORT,
        )
        whisper = TranscriptionClientPool("whisper", "http://whisper:9666")
        qwen = TranscriptionClientPool("qwen", "http://qwen-asr:8080") if os.getenv("QWEN_URLS") else None
        self.transcription = TranscriptionFlow(whisper=whisper, qwen=qwen)
        nemotron = DiarizationClientPool("nemotron", "http://nemotron:8080") if os.getenv("NEMOTRON_URLS") else None
        pyannote = DiarizationClientPool("pyannote", "http://pyannote:8080") if os.getenv("PYANNOTE_URLS") else None
        self.diarization = DiarizationFlow(nemotron=nemotron, pyannote=pyannote)
        self.chunker = SegmentChunker(max_chars=AUDIO_CHUNK_MAX_CHARS)
        self.pipeline = PipelineDefinition.load()

    async def _dispatch_inferences(self, job_id: str, chunks: list) -> int:
        """Own the inference dispatch from the audio fan-out (D3)."""

        async def publish(message: Dict[str, Any]) -> None:
            await self._channel.default_exchange.publish(
                aio_pika.Message(
                    body=json.dumps(message).encode(),
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                    content_type="application/json",
                ),
                routing_key=INFERENCES_QUEUE,
            )

        def set_counter(suffix: str, value: int) -> None:
            self.redis_client.setex(inference_counter_key(job_id, suffix), INFERENCES_TTL_SECONDS, value)

        return await dispatch_inference_chunks(
            publish=publish,
            set_counter=set_counter,
            job_id=job_id,
            chunks=chunks,
        )

    async def _transcribe(
        self, message: Dict[str, Any], audio_bytes: bytes
    ) -> Tuple[TranscriptionResult, Optional[DiarizationResult]]:
        """Transcribe the audio and, if asked, diarize it at the same time and give each segment its speaker.

        When diarizing, the diarizer is checked before transcribing, and a failure of either service fails the job.
        """
        filename = message.get("filename", "audio")
        transcribe = partial(
            self.transcription.transcribe, audio_bytes=audio_bytes, filename=filename, language=message.get("language")
        )
        loop = asyncio.get_running_loop()
        if not message.get("diarize"):
            return await loop.run_in_executor(None, transcribe), None

        num_speakers = message.get("num_speakers")
        self.diarization.engine_for(num_speakers)
        result, diarization = await asyncio.gather(
            loop.run_in_executor(None, partial(transcribe, word_timestamps=True)),
            loop.run_in_executor(None, partial(self.diarization.diarize, audio_bytes, filename, num_speakers)),
        )
        result.segments = split_by_speaker(result.segments or [], diarization.turns)
        result.text = " ".join(segment.text for segment in result.segments)
        return result, diarization

    async def process_message(self, message: Dict[str, Any]) -> None:
        job_id = message.get("job_id")

        try:
            self.redis_client.hset(f"orchestrator:job:{job_id}:status", "status", "transcribing")
            self.event_bus.publish_stage_event(job_id, "stage.started", "audio")

            document_path = message["document_path"]
            document_path = validate_upload_path(document_path, UPLOAD_PATH)
            with open(document_path, "rb") as f:
                audio_bytes = f.read()

            size_mb = len(audio_bytes) / (1024 * 1024)
            if size_mb > MAX_AUDIO_SIZE_MB:
                raise ValueError(f"Audio file size {size_mb:.1f}MB exceeds limit of {MAX_AUDIO_SIZE_MB}MB")

            self._raise_if_cancelled(job_id)

            result, diarization = await self._transcribe(message, audio_bytes)

            text = result.text
            chunks = self.chunker.chunk(result)

            text_ref = STORE.put(text.encode("utf-8"))
            self.redis_client.set(f"orchestrator:job:{job_id}:text", text_ref)
            chunks_ref = STORE.put(json.dumps(chunks).encode("utf-8"))
            self.redis_client.set(f"orchestrator:job:{job_id}:chunks", chunks_ref)

            audio_metadata = {
                "language": result.language,
                "duration_seconds": result.duration_seconds,
                "segment_count": len(result.segments) if result.segments else 0,
                "asr_model": result.model,
                "has_diarization": diarization is not None,
            }
            if diarization:
                audio_metadata["diarization_model"] = diarization.model
                audio_metadata["speakers"] = speaker_stats(result.segments)
            set_job_key(
                self.redis_client,
                job_id,
                "metadata:audio",
                json.dumps(audio_metadata),
            )

            if result.segments:
                segments = [
                    {
                        "start": s.start,
                        "end": s.end,
                        "start_offset": start_offset,
                        "end_offset": end_offset,
                        **({"speaker": s.speaker} if s.speaker else {}),
                        "text": s.text,
                    }
                    for s, (start_offset, end_offset) in zip(result.segments, segment_offsets(result.segments))
                ]
                segments_ref = STORE.put(json.dumps(segments).encode("utf-8"))
                set_job_key(self.redis_client, job_id, "audio_segments", segments_ref)

            self.redis_client.hset(f"orchestrator:job:{job_id}:steps", "audio", "completed")
            self.event_bus.publish_stage_event(
                job_id,
                "stage.completed",
                "audio",
                metadata={"text_ref": text_ref, "chunks_ref": chunks_ref},
            )

            job_message = {
                "job_id": job_id,
                "document_metadata": audio_metadata,
            }
            if message.get("entity_types"):
                job_message["entity_types"] = message["entity_types"]
            features = message.get("features") or []
            if features:
                job_message["features"] = features

            profile = message.get("profile", "full")
            self._raise_if_cancelled(job_id)
            target_queues = self.pipeline.queues_for(entry="audio", features=features, profile=profile)

            # Inference dispatch is owned by the entry stage (D3).
            if INFERENCES_QUEUE in target_queues:
                if await self._dispatch_inferences(job_id, chunks) == 0:
                    target_queues = skip_empty_inference_stage(target_queues, self.redis_client, job_id)

            # Chunk messages already went to `inferences`; never publish the
            # job envelope there (it lacks chunk_id/chunk_text and the
            # inference consumer rejects it).
            envelope_queues = [queue for queue in target_queues if queue != INFERENCES_QUEUE]

            for qs in target_queues:
                try:
                    self.event_bus.publish_stage_event(job_id, "stage.queued", qs)
                except Exception:
                    pass
            job_message_json = json.dumps(job_message).encode()
            for queue_name in envelope_queues:
                await self._channel.default_exchange.publish(
                    aio_pika.Message(
                        body=job_message_json,
                        delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                        content_type="application/json",
                    ),
                    routing_key=queue_name,
                )

            self.event_bus.publish_job_progress(job_id, 25, "processing")
            self.jobs_total.labels(status="completed").inc()

        except Exception as e:
            if job_id:
                self.redis_client.hset(f"orchestrator:job:{job_id}:status", "status", "failed")
                self.redis_client.set(f"orchestrator:job:{job_id}:error", str(e))
                self.event_bus.publish_job_failed(job_id, str(e))
                self.jobs_total.labels(status="failed").inc()
            raise


def main() -> None:
    """Main entry point. Runs the async worker until a termination signal."""
    worker = AudioWorker()
    asyncio.run(worker.run())


if __name__ == "__main__":
    main()
