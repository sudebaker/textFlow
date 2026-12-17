import re
import unicodedata
from typing import Iterable, List

from app.models import Segment, Word

SENTENCE_END = re.compile(r"[.?!。？！][^\w\s]*$")


def _is_aligned(char: str) -> bool:
    """Characters the forced aligner keeps in its items: letters, digits and apostrophes."""
    return char == "'" or unicodedata.category(char)[0] in "LN"


def attach_text(text: str, items: Iterable) -> List[Word]:
    """Give each aligned item its stretch of the transcript: the spaces before it and the punctuation after it.

    The aligner drops spaces and punctuation, so items are matched to the text by counting the characters it keeps.
    """
    words = []
    position = 0
    for item in items:
        begin = position
        pending = sum(_is_aligned(char) for char in item.text)
        while pending and position < len(text):
            if _is_aligned(text[position]):
                pending -= 1
            position += 1
        while position < len(text) and not _is_aligned(text[position]) and not text[position].isspace():
            position += 1
        words.append(Word(start=item.start_time, end=max(item.start_time, item.end_time), text=text[begin:position]))
    return words


def split_sentences(words: List[Word], with_words: bool = False) -> List[Segment]:
    """Group words into segments, closing one at every word that ends a sentence; keep the words if asked."""
    segments = []
    current: List[Word] = []
    for word in words:
        current.append(word)
        if SENTENCE_END.search(word.text):
            segments.append(_segment(len(segments), current, with_words))
            current = []
    if current:
        segments.append(_segment(len(segments), current, with_words))
    return segments


def _segment(index: int, words: List[Word], with_words: bool) -> Segment:
    text = "".join(word.text for word in words).strip()
    return Segment(id=index, start=words[0].start, end=words[-1].end, text=text, words=words if with_words else None)
