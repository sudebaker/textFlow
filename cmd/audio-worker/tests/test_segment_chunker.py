import pytest
from segment_chunker import SegmentChunker, _simple_chunk, segment_offsets

from pkg.audio_client.models import AudioSegment, TranscriptionResult


class TestSegmentChunker:
    """Tests for SegmentChunker."""

    def test_basic_chunking_no_segments(self):
        """Test fallback to simple chunking when no segments."""
        result = TranscriptionResult(text="Short text")
        chunker = SegmentChunker(max_chars=50)
        chunks = chunker.chunk(result)

        assert len(chunks) == 1
        assert chunks[0]["text"] == "Short text"
        assert "chunk_id" in chunks[0]
        assert "start_offset" in chunks[0]
        assert "end_offset" in chunks[0]
        assert "token_count" in chunks[0]

    def test_diarized_segments_of_several_speakers_share_a_chunk(self):
        """Test segments of different speakers go in the same chunk, with its speakers in their own field."""
        segments = [
            AudioSegment(start=0.0, end=5.2, text="Hola, buenos días.", speaker="int1"),
            AudioSegment(start=5.3, end=10.1, text="Buenas, ¿en qué le puedo ayudar?", speaker="int2"),
            AudioSegment(start=10.2, end=15.0, text="Tengo un problema con mi factura.", speaker="int2"),
        ]
        result = TranscriptionResult(
            text="Full text",
            segments=segments,
        )
        chunker = SegmentChunker(max_chars=1500)
        chunks = chunker.chunk(result)

        assert [(c["speakers"], c["start"], c["end"], c["text"]) for c in chunks] == [
            (
                ["int1", "int2"],
                0.0,
                15.0,
                "Hola, buenos días. Buenas, ¿en qué le puedo ayudar? Tengo un problema con mi factura.",
            )
        ]

    def test_speakers_are_listed_once_in_order_of_appearance(self):
        """Test a speaker who talks several times in a chunk appears once, where it first spoke."""
        turns = [("int2", "Sí."), ("int1", "¿Seguro?"), ("int2", "Seguro.")]
        segments = [
            AudioSegment(start=float(i), end=float(i + 1), text=text, speaker=speaker)
            for i, (speaker, text) in enumerate(turns)
        ]
        chunks = SegmentChunker(max_chars=1500).chunk(
            TranscriptionResult(text="Sí. ¿Seguro? Seguro.", segments=segments)
        )

        assert [c["speakers"] for c in chunks] == [["int2", "int1"]]

    def test_max_char_limit_splits_chunk(self):
        """Test max char limit splits a single speaker turn into multiple chunks."""
        segments = [
            AudioSegment(start=0.0, end=10.0, text="A" * 2000, speaker="int1"),
        ]
        result = TranscriptionResult(text="Long text", segments=segments)
        chunker = SegmentChunker(max_chars=500)
        chunks = chunker.chunk(result)

        assert len(chunks) > 1
        assert all(c["speakers"] == ["int1"] and (c["start"], c["end"]) == (0.0, 10.0) for c in chunks)

    @pytest.mark.parametrize("max_chars", [20, 45, 1500])
    def test_offsets_are_character_positions_in_text(self, max_chars):
        """Test every chunk is the slice of the transcript text given by its offsets."""
        texts = ["Buenas tardes.", "Hoy vamos a hablar de Puno, donde nació mi abuela.", "Y luego se fue a Lima."]
        segments = [AudioSegment(start=float(i), end=float(i + 1), text=text) for i, text in enumerate(texts)]
        result = TranscriptionResult(text=" ".join(texts), segments=segments)
        chunks = SegmentChunker(max_chars=max_chars).chunk(result)

        assert [result.text[c["start_offset"] : c["end_offset"]] for c in chunks] == [c["text"] for c in chunks]

    @pytest.mark.parametrize("max_chars", [20, 45, 1500])
    def test_offsets_with_speakers_are_character_positions_in_text(self, max_chars):
        """Test chunks of diarized segments are still the slices of the transcript text given by their offsets."""
        turns = [("int1", "Buenas tardes."), ("int2", "Hoy vamos a hablar de Puno."), ("int2", "Y de Lima.")]
        segments = [
            AudioSegment(start=float(i), end=float(i + 1), text=text, speaker=speaker)
            for i, (speaker, text) in enumerate(turns)
        ]
        result = TranscriptionResult(text=" ".join(text for _, text in turns), segments=segments)
        chunks = SegmentChunker(max_chars=max_chars).chunk(result)

        assert [result.text[c["start_offset"] : c["end_offset"]] for c in chunks] == [c["text"] for c in chunks]
        assert chunks[0]["speakers"][0] == "int1" and chunks[-1]["speakers"][-1] == "int2"

    def test_chunks_without_speakers_have_no_speakers_field(self):
        """Test a transcript without diarization gives chunks with their times but without a speakers field."""
        segments = [
            AudioSegment(start=0.0, end=1.0, text="Buenas tardes."),
            AudioSegment(start=1.0, end=2.0, text="Hola."),
        ]
        result = TranscriptionResult(text="Buenas tardes. Hola.", segments=segments)
        chunks = SegmentChunker(max_chars=1500).chunk(result)

        assert [(c["start"], c["end"], c["text"]) for c in chunks] == [(0.0, 2.0, "Buenas tardes. Hola.")]
        assert "speakers" not in chunks[0]

    def test_chunk_times_are_those_of_its_first_and_last_segments(self):
        """Test each chunk starts with its first segment and ends with its last one."""
        texts = ["Sí.", "Claro que sí.", "Vale.", "Muy bien."]
        segments = [AudioSegment(start=i * 2.0, end=i * 2.0 + 1.5, text=text) for i, text in enumerate(texts)]
        chunks = SegmentChunker(max_chars=30).chunk(TranscriptionResult(text=" ".join(texts), segments=segments))

        assert [(c["start"], c["end"]) for c in chunks] == [(0.0, 5.5), (6.0, 7.5)]

    def test_spaces_between_segments_count_towards_max_chars(self):
        """Test a segment that only fits without the joining spaces starts a new chunk instead of being cut."""
        texts = ["Sí.", "Claro que sí.", "Vale.", "Muy bien."]
        segments = [AudioSegment(start=float(i), end=float(i + 1), text=text) for i, text in enumerate(texts)]
        result = TranscriptionResult(text=" ".join(texts), segments=segments)
        chunks = SegmentChunker(max_chars=30).chunk(result)

        assert [c["text"] for c in chunks] == ["Sí. Claro que sí. Vale.", "Muy bien."]

    def test_output_format_matches_chunk_text(self):
        """Test output format matches chunk_text() structure."""
        result = TranscriptionResult(text="Sample text for chunking")
        chunker = SegmentChunker()
        chunks = chunker.chunk(result)

        assert all(
            "chunk_id" in c and "text" in c and "start_offset" in c and "end_offset" in c and "token_count" in c
            for c in chunks
        )

    def test_segment_offsets_are_character_positions_in_text(self):
        """Test each segment is the slice of the transcript text given by its offsets."""
        texts = ["Buenas tardes.", "", "Hoy vamos a hablar de Puno.", "你好。"]
        segments = [AudioSegment(start=float(i), end=float(i + 1), text=text) for i, text in enumerate(texts)]
        text = " ".join(texts)

        assert [text[start:end] for start, end in segment_offsets(segments)] == texts

    def test_simple_chunk_format(self):
        """Test _simple_chunk produces correct format."""
        chunks = _simple_chunk("Hello world test", 10)

        assert all(
            "chunk_id" in c and "text" in c and "start_offset" in c and "end_offset" in c and "token_count" in c
            for c in chunks
        )
