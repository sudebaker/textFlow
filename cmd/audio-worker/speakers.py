import re
from bisect import bisect_left, bisect_right
from itertools import accumulate
from typing import Collection, Dict, List, Sequence

from pkg.audio_client.models import AudioSegment, SpeakerTurn, Word

SENTENCE_END = re.compile(r"[.?!。？！][^\w\s]*$")


def _fit(word: Word, turn: SpeakerTurn) -> tuple:
    """How well a turn fits a word: its overlap with the word, then how close it is to the word's midpoint."""
    middle = (word.start + word.end) / 2
    return min(word.end, turn.end) - max(word.start, turn.start), -max(turn.start - middle, middle - turn.end, 0)


def assign_speakers(words: Sequence[Word], turns: Sequence[SpeakerTurn]) -> List[str]:
    """Speaker of each word: the turn that overlaps it the most or, when none does, the nearest one.

    Ties go to the turn that starts first. Each word is only compared with the turns that can overlap it and the
    nearest turn on each side, which gives the same result as comparing it with all of them.
    """
    turns = sorted(turns, key=lambda turn: (turn.start, turn.end))
    starts = [turn.start for turn in turns]
    longest = max(turn.end - turn.start for turn in turns)
    latest_end = list(accumulate(range(len(turns)), lambda best, i: i if turns[i].end > turns[best].end else best))
    speakers = []
    for word in words:
        low = bisect_left(starts, word.start - longest)
        high = bisect_right(starts, word.end)
        candidates = [latest_end[low - 1]] if low else []
        candidates += range(low, min(high + 1, len(turns)))
        speakers.append(turns[max(candidates, key=lambda i: _fit(word, turns[i]))].speaker)
    return speakers


def relabel(speakers: Sequence[str]) -> List[str]:
    """Rename the speakers int1, int2... in order of first appearance."""
    labels: Dict[str, str] = {}
    return [labels.setdefault(speaker, f"int{len(labels) + 1}") for speaker in speakers]


def build_segments(words: Sequence[Word], speakers: Sequence[str], ends: Collection[int]) -> List[AudioSegment]:
    """Group consecutive words of a speaker into segments.

    A segment closes at every speaker change, at every word that ends a sentence and at every position in ends.
    """
    segments = []
    first = 0
    for i, word in enumerate(words):
        if i + 1 == len(words) or i in ends or speakers[i + 1] != speakers[i] or SENTENCE_END.search(word.text):
            group = words[first : i + 1]
            text = "".join(w.text for w in group).strip()
            if text:
                segments.append(AudioSegment(start=group[0].start, end=group[-1].end, text=text, speaker=speakers[i]))
            first = i + 1
    return segments


def split_by_speaker(segments: Sequence[AudioSegment], turns: Sequence[SpeakerTurn]) -> List[AudioSegment]:
    """Rebuild the transcript segments from their words so that each one belongs to a single speaker.

    The segments keep the cuts of the transcript and add one at every speaker change and sentence end. A segment
    without words counts as a single word, so its text is never lost.
    """
    words: List[Word] = []
    ends = set()
    for segment in segments:
        words += segment.words or [Word(start=segment.start, end=segment.end, text=f" {segment.text}")]
        ends.add(len(words) - 1)
    if not words:
        return []
    if not turns:
        raise ValueError("The diarization found no speech in a transcript with words")
    return build_segments(words, relabel(assign_speakers(words, turns)), ends)


def speaker_stats(segments: Sequence[AudioSegment]) -> List[dict]:
    """Speech time and number of turns of each speaker, in order of first appearance.

    The speech time adds up the segments of the speaker, and a turn is a run of consecutive segments of the speaker.
    """
    stats: Dict[str, dict] = {}
    previous = None
    for segment in segments:
        entry = stats.setdefault(segment.speaker, {"id": segment.speaker, "speech_seconds": 0.0, "turns": 0})
        entry["speech_seconds"] += segment.end - segment.start
        entry["turns"] += segment.speaker != previous
        previous = segment.speaker
    return [{**entry, "speech_seconds": round(entry["speech_seconds"], 2)} for entry in stats.values()]
