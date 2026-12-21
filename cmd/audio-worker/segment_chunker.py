from typing import List, Sequence, Tuple

from pkg.audio_client.models import AudioSegment, TranscriptionResult

CHARS_PER_TOKEN = 4


def _simple_chunk(text: str, max_chars: int) -> List[dict]:
    """Split text into character-based chunks mirroring chunk_text() format."""
    chunks = []
    start = 0
    chunk_num = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        chunks.append(
            {
                "chunk_id": f"chunk_{chunk_num:03d}",
                "text": text[start:end],
                "start_offset": start,
                "end_offset": end,
                "token_count": (end - start) // CHARS_PER_TOKEN,
            }
        )
        if end >= len(text):
            break
        start = end
        chunk_num += 1
    return chunks


def segment_offsets(segments: Sequence[AudioSegment]) -> List[Tuple[int, int]]:
    """Character span of each segment in the transcript text, which joins the segment texts with spaces."""
    spans = []
    position = 0
    for segment in segments:
        spans.append((position, position + len(segment.text)))
        position += len(segment.text) + 1
    return spans


class SegmentChunker:
    """Groups consecutive transcript segments into text chunks.

    Output format matches chunk_text() in extraction-worker, plus the times of each chunk and, with diarization,
    its speakers, so downstream workers receive the same chunk structure regardless of content type.
    """

    def __init__(self, max_chars: int = 1500):
        self.max_chars = max_chars

    def chunk(self, result: TranscriptionResult) -> List[dict]:
        if not result.segments:
            return _simple_chunk(result.text, self.max_chars)
        return self._chunk_segments(result.segments)

    def _chunk_segments(self, segments: List[AudioSegment]) -> List[dict]:
        """Join consecutive segments while they fit in max_chars, whoever speaks; split a longer segment.

        Offsets are character positions in the transcript text, and start and end are the times of the first and
        last segment. The speakers go in their own field, in order of appearance, never in the chunk text.
        """
        spans = segment_offsets(segments)
        groups: List[List[int]] = []
        for i, (_, end) in enumerate(spans):
            if groups and end - spans[groups[-1][0]][0] <= self.max_chars:
                groups[-1].append(i)
            else:
                groups.append([i])

        chunks: List[dict] = []
        for group in groups:
            offset = spans[group[0]][0]
            speakers = list(dict.fromkeys(segments[i].speaker for i in group if segments[i].speaker))
            for piece in _simple_chunk(" ".join(segments[i].text for i in group), self.max_chars):
                piece["chunk_id"] = f"chunk_{len(chunks):03d}"
                piece["start_offset"] += offset
                piece["end_offset"] += offset
                piece["start"] = segments[group[0]].start
                piece["end"] = segments[group[-1]].end
                if speakers:
                    piece["speakers"] = speakers
                chunks.append(piece)
        return chunks
