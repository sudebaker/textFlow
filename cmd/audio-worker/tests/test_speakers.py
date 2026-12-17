import random

import pytest
from speakers import (
    assign_speakers,
    build_segments,
    relabel,
    speaker_stats,
    split_by_speaker,
)

from pkg.audio_client.models import AudioSegment, SpeakerTurn, Word


def turn(start, end, speaker):
    return SpeakerTurn(start=start, end=end, speaker=speaker)


def word(start, end, text):
    return Word(start=start, end=end, text=text)


def brute_force(words, turns):
    """The rule of the benchmark's cpWER, comparing each word with every turn."""
    turns = sorted(turns, key=lambda t: (t.start, t.end))
    speakers = []
    for w in words:
        middle = (w.start + w.end) / 2
        best = max(
            turns,
            key=lambda t: (min(w.end, t.end) - max(w.start, t.start), -max(t.start - middle, middle - t.end, 0)),
        )
        speakers.append(best.speaker)
    return speakers


class TestAssignSpeakers:
    def test_word_goes_to_the_turn_that_overlaps_it_most(self):
        turns = [turn(0.0, 1.2, "A"), turn(1.2, 3.0, "B")]
        assert assign_speakers([word(1.0, 1.8, " hola")], turns) == ["B"]

    def test_word_in_a_pause_goes_to_the_nearest_turn(self):
        turns = [turn(0.0, 1.0, "A"), turn(3.0, 4.0, "B")]
        words = [word(1.2, 1.4, " uno"), word(2.6, 2.8, " dos")]
        assert assign_speakers(words, turns) == ["A", "B"]

    def test_zero_length_word_goes_to_the_turn_that_contains_it(self):
        turns = [turn(0.0, 1.0, "A"), turn(1.0, 2.0, "B"), turn(2.0, 3.0, "C")]
        assert assign_speakers([word(1.5, 1.5, " sí")], turns) == ["B"]

    def test_same_overlap_goes_to_the_turn_closest_to_the_middle_of_the_word(self):
        turns = [turn(0.0, 1.0, "A"), turn(1.5, 2.5, "B")]
        assert assign_speakers([word(0.0, 4.0, " entonces")], turns) == ["B"]

    @pytest.mark.parametrize(
        "turns",
        [
            [turn(2.0, 3.0, "B"), turn(0.0, 1.0, "A")],
            [turn(1.4, 1.6, "B"), turn(0.0, 10.0, "A")],
        ],
    )
    def test_ties_go_to_the_turn_that_starts_first(self, turns):
        assert assign_speakers([word(1.4, 1.6, " eh")], turns) == ["A"]

    def test_long_turn_that_starts_long_before_the_word(self):
        turns = [turn(0.0, 100.0, "A"), turn(50.0, 51.0, "B"), turn(52.0, 53.0, "C")]
        assert assign_speakers([word(80.0, 80.5, " bueno")], turns) == ["A"]

    @pytest.mark.parametrize("seed", range(20))
    def test_same_result_as_comparing_with_every_turn(self, seed):
        rng = random.Random(seed)
        turns = []
        for _ in range(rng.randint(1, 40)):
            start = round(rng.uniform(0, 60), 2)
            turns.append(turn(start, round(start + rng.choice([0, 0.3, 2, 15]) * rng.random(), 2), rng.choice("ABCD")))
        words = []
        for _ in range(200):
            start = round(rng.uniform(-5, 70), 2)
            words.append(word(start, round(start + rng.choice([0, 0.2, 1]) * rng.random(), 2), " x"))
        assert assign_speakers(words, turns) == brute_force(words, turns)


class TestRelabel:
    def test_speakers_are_numbered_by_first_appearance(self):
        assert relabel(["int3", "int3", "int1", "int3"]) == ["int1", "int1", "int2", "int1"]


class TestBuildSegments:
    def test_cut_at_speaker_change_and_sentence_end(self):
        words = [
            word(0.0, 0.4, " Hola,"),
            word(0.4, 0.8, " ¿qué"),
            word(0.8, 1.2, " tal?"),
            word(1.2, 1.6, " Muy"),
            word(1.6, 2.0, " bien"),
            word(2.0, 2.4, " gracias."),
        ]
        segments = build_segments(words, ["int1", "int1", "int1", "int1", "int2", "int2"], set())
        assert [(s.start, s.end, s.speaker, s.text) for s in segments] == [
            (0.0, 1.2, "int1", "Hola, ¿qué tal?"),
            (1.2, 1.6, "int1", "Muy"),
            (1.6, 2.4, "int2", "bien gracias."),
        ]

    def test_cut_at_the_given_positions(self):
        words = [word(0.0, 0.4, " pues"), word(0.4, 0.8, " nada"), word(0.8, 1.2, " vamos"), word(1.2, 1.6, " allí")]
        segments = build_segments(words, ["int1"] * 4, {1})
        assert [(s.start, s.end, s.text) for s in segments] == [(0.0, 0.8, "pues nada"), (0.8, 1.6, "vamos allí")]

    def test_sentence_end_followed_by_closing_marks(self):
        words = [word(0.0, 0.5, " Dijo «vale».)"), word(0.5, 1.0, " Luego")]
        segments = build_segments(words, ["int1", "int1"], set())
        assert [s.text for s in segments] == ["Dijo «vale».)", "Luego"]

    def test_decimal_point_is_not_a_sentence_end(self):
        words = [word(0.0, 0.5, " 3.5"), word(0.5, 1.0, " metros")]
        assert [s.text for s in build_segments(words, ["int1", "int1"], set())] == ["3.5 metros"]

    def test_chinese_words_are_joined_without_spaces(self):
        words = [word(0.0, 0.3, "你好"), word(0.3, 0.6, "吗？"), word(0.6, 0.9, "我"), word(0.9, 1.2, "很好。")]
        segments = build_segments(words, ["int1", "int1", "int2", "int2"], set())
        assert [(s.speaker, s.text) for s in segments] == [("int1", "你好吗？"), ("int2", "我很好。")]

    def test_segments_without_text_are_dropped(self):
        words = [word(0.0, 0.2, " "), word(0.2, 0.6, " Sí.")]
        assert [s.text for s in build_segments(words, ["int1", "int2"], set())] == ["Sí."]


class TestSplitBySpeaker:
    def test_a_whisper_segment_with_a_speaker_change_is_split(self):
        segments = [
            AudioSegment(
                start=32.1,
                end=38.0,
                text="Muy bien. Buenas tardes",
                words=[
                    word(32.1, 32.5, " Muy"),
                    word(32.5, 33.4, " bien."),
                    word(33.7, 34.2, " Buenas"),
                    word(34.2, 34.8, " tardes"),
                ],
            )
        ]
        turns = [turn(32.0, 33.5, "int2"), turn(33.6, 35.0, "int1")]
        result = split_by_speaker(segments, turns)
        assert [(s.start, s.end, s.speaker, s.text) for s in result] == [
            (32.1, 33.4, "int1", "Muy bien."),
            (33.7, 34.8, "int2", "Buenas tardes"),
        ]

    def test_the_cuts_of_the_transcript_are_kept(self):
        segments = [
            AudioSegment(
                start=0.0, end=1.0, text="pues nada", words=[word(0.0, 0.5, " pues"), word(0.5, 1.0, " nada")]
            ),
            AudioSegment(
                start=1.2, end=2.0, text="vamos allí", words=[word(1.2, 1.6, " vamos"), word(1.6, 2.0, " allí")]
            ),
        ]
        result = split_by_speaker(segments, [turn(0.0, 2.0, "int1")])
        assert [(s.start, s.end, s.speaker, s.text) for s in result] == [
            (0.0, 1.0, "int1", "pues nada"),
            (1.2, 2.0, "int1", "vamos allí"),
        ]

    def test_speaker_without_words_disappears(self):
        segments = [AudioSegment(start=0.0, end=2.0, text="Hola", words=[word(0.0, 2.0, " Hola")])]
        turns = [turn(0.0, 0.3, "int1"), turn(0.3, 2.0, "int2"), turn(5.0, 6.0, "int3")]
        assert [s.speaker for s in split_by_speaker(segments, turns)] == ["int1"]

    def test_segment_without_words_is_kept_whole(self):
        segments = [
            AudioSegment(start=0.0, end=1.0, text="Hola.", words=[word(0.0, 1.0, " Hola.")]),
            AudioSegment(start=1.0, end=3.0, text="Sin palabras", words=None),
        ]
        turns = [turn(0.0, 1.0, "int1"), turn(1.0, 3.0, "int2")]
        result = split_by_speaker(segments, turns)
        assert [(s.start, s.end, s.speaker, s.text) for s in result] == [
            (0.0, 1.0, "int1", "Hola."),
            (1.0, 3.0, "int2", "Sin palabras"),
        ]

    def test_no_segments(self):
        assert split_by_speaker([], [turn(0.0, 1.0, "int1")]) == []

    def test_words_without_turns_is_an_error(self):
        segments = [AudioSegment(start=0.0, end=1.0, text="Hola", words=[word(0.0, 1.0, " Hola")])]
        with pytest.raises(ValueError):
            split_by_speaker(segments, [])


class TestSpeakerStats:
    def test_speech_time_and_turns_by_first_appearance(self):
        segments = [
            AudioSegment(start=0.0, end=1.5, text="a", speaker="int1"),
            AudioSegment(start=1.5, end=2.0, text="b", speaker="int1"),
            AudioSegment(start=2.0, end=4.333, text="c", speaker="int2"),
            AudioSegment(start=4.5, end=5.0, text="d", speaker="int1"),
        ]
        assert speaker_stats(segments) == [
            {"id": "int1", "speech_seconds": 2.5, "turns": 2},
            {"id": "int2", "speech_seconds": 2.33, "turns": 1},
        ]

    def test_no_segments(self):
        assert speaker_stats([]) == []
