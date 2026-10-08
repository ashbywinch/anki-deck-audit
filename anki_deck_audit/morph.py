"""Morphological extraction from Russian text via pymorphy3.

Every analysis consumes :class:`Word` objects: one per Cyrillic token, with
part of speech, gender, number, case, tense, aspect, and person where the
dictionary supplies them. English text and parenthetical annotations in
Anki fields are dropped by the Cyrillic-only tokenizer.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from functools import lru_cache

import pymorphy3

_TAG_RE = re.compile(r"<[^>]+>")
_WORD_RE = re.compile(r"[а-яё]+")
_CASE_FOLD = {
    "gen1": "gent",
    "gen2": "gent",
    "acc2": "accs",
    "loc1": "loct",
    "loc2": "loct",
    "ins1": "ablt",
    "ins2": "ablt",
    "voct": "nomn",
}
_INTERESTING_POS = {
    "NOUN",
    "ADJF",
    "ADJS",
    "VERB",
    "INFN",
    "NPRO",
    "PREP",
    "PRTF",
    "PRTS",
    "PRED",
    "PRCL",
    "CONJ",
}


@lru_cache(maxsize=1)
def analyzer() -> pymorphy3.MorphAnalyzer:
    """One shared analyzer; loading the dictionary is the slow part."""
    return pymorphy3.MorphAnalyzer()


@dataclass(frozen=True)
class Word:
    text: str
    normalized: str
    pos: str
    gender: str | None
    number: str | None
    case: str | None
    tense: str | None
    aspect: str | None
    person: str | None

    @property
    def is_adjective(self) -> bool:
        return self.pos in {"ADJF", "ADJS"}

    @property
    def is_verb(self) -> bool:
        return self.pos in {"VERB", "INFN", "PRTF", "PRTS", "GRND"}

    @property
    def is_past(self) -> bool:
        return self.tense == "past"

    @property
    def gender_number(self) -> str:
        """Canonical gender/number combo: ``plur`` for plurals, else ``<gender>/sing``."""
        if self.number == "plur":
            return "plur"
        return f"{self.gender or '?'}/sing"

    @property
    def person_number(self) -> str:
        return f"{self.person or '?'}/{self.number or '?'}"


def clean_text(raw: str) -> str:
    """Strip HTML tags and decode entities from an Anki field value."""
    return html.unescape(_TAG_RE.sub("", raw))


def analyze(sentence: str) -> list[Word]:
    """Parse a Russian sentence into words; unknown tokens carry POS ``UNKN``."""
    out: list[Word] = []
    for token in _WORD_RE.findall(sentence.lower()):
        parsed = analyzer().parse(token)
        if not parsed:
            out.append(
                Word(
                    text=token,
                    normalized=token,
                    pos="UNKN",
                    gender=None,
                    number=None,
                    case=None,
                    tense=None,
                    aspect=None,
                    person=None,
                )
            )
            continue
        best = parsed[0]
        if best.tag.POS is None:
            out.append(
                Word(
                    text=token,
                    normalized=token,
                    pos="UNKN",
                    gender=None,
                    number=None,
                    case=None,
                    tense=None,
                    aspect=None,
                    person=None,
                )
            )
            continue
        pos = str(best.tag.POS)
        if pos not in _INTERESTING_POS:
            continue
        case = best.tag.case
        if case:
            case = _CASE_FOLD.get(case, case)
        out.append(
            Word(
                text=token,
                normalized=best.normal_form,
                pos=pos,
                gender=best.tag.gender,
                number=best.tag.number,
                case=case,
                tense=best.tag.tense,
                aspect=best.tag.aspect,
                person=best.tag.person,
            )
        )
    return out