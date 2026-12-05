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
from pymorphy3.analyzer import Parse


@dataclass(frozen=True)
class Morphology:
    """One language's pymorphy-backed morphology (Russian by default)."""

    lang: str = "ru"

    TAG_RE = re.compile(r"<[^>]+>")
    # Hyphenated words (когда-то, из-за) stay one token: pymorphy3 knows them,
    # and splitting them makes the lemma comparison fail.
    WORD_RE = re.compile(r"[а-яё]+(?:-[а-яё]+)*")
    # Anki's stress marks are combining acute accents after the stressed vowel.
    # pymorphy3 treats them as part of the word and fails to parse (судья́,
    # вода́, светло́) — every lookup strips them first.
    STRESS_RE = re.compile("\u0301")
    CASE_FOLD = {
        "gen1": "gent",
        "gen2": "gent",
        "acc2": "accs",
        "loc1": "loct",
        "loc2": "loct",
        "ins1": "ablt",
        "ins2": "ablt",
        "voct": "nomn",
    }
    INTERESTING_POS = {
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

    @dataclass(frozen=True)
    class WordForm:
        """One inflected form in a word's paradigm."""

        text: str
        pos: str | None
        gender: str | None
        number: str | None
        case: str | None
        tense: str | None
        person: str | None
        aspect: str | None

        @property
        def signature(self) -> tuple[str | None, ...]:
            """What makes this form distinct from its siblings, for authoring."""
            return (self.pos, self.gender, self.number, self.case, self.tense, self.person)

    @staticmethod
    @lru_cache(maxsize=1)
    def analyzer() -> pymorphy3.MorphAnalyzer:
        """One shared analyzer; loading the dictionary is the slow part."""
        return pymorphy3.MorphAnalyzer()

    @staticmethod
    def normalized_words(text: str) -> set[str]:
        """Lower-cased words with sentence punctuation removed and ё folded to е."""
        return {token.lower().strip(".,!?;:") for token in text.replace("ё", "е").split()}

    @classmethod
    def clean_text(cls, raw: str) -> str:
        """Strip HTML tags and decode entities from an Anki field value."""
        return html.unescape(cls.TAG_RE.sub("", raw))

    @classmethod
    def strip_stress(cls, text: str) -> str:
        """Remove Anki's combining acute accents so pymorphy3 can parse the word."""
        return cls.STRESS_RE.sub("", text)

    @classmethod
    def _word_from_parse(cls, token: str, best: Parse) -> Word:
        tag = best.tag
        case = tag.case
        if case:
            case = cls.CASE_FOLD.get(case, case)
        return cls.Word(
            text=token,
            normalized=best.normal_form,
            pos=str(tag.POS),
            gender=tag.gender,
            number=tag.number,
            case=case,
            tense=tag.tense,
            aspect=tag.aspect,
            person=tag.person,
        )

    @classmethod
    def read_tokens(cls, sentence: str) -> list[Word]:
        """Every Cyrillic token with its best parse, all parts of speech included.

        Unlike :func:`analyze`, nothing is filtered: sentence validation needs
        the adverbs and particles that grammar-coverage analysis deliberately
        drops, and it needs the token's own tags (gender/number/case) to check
        agreement, not just the normalized lemma.
        """
        out: list[cls.Word] = []
        for token in cls.WORD_RE.findall(cls.strip_stress(sentence.lower())):
            parsed = cls.analyzer().parse(token)
            if not parsed or parsed[0].tag.POS is None:
                out.append(
                    cls.Word(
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
            out.append(cls._word_from_parse(token, parsed[0]))
        return out

    @classmethod
    def analyze(cls, sentence: str) -> list[Word]:
        """Parse a Russian sentence into grammar-relevant words.

        Unknown tokens carry POS ``UNKN``; adverbs, particles and other
        non-grammatical parts of speech are dropped.
        """
        return [word for word in cls.read_tokens(sentence) if word.pos in cls.INTERESTING_POS or word.pos == "UNKN"]

    @classmethod
    def readings(cls, token: str) -> list[Word]:
        """Every parse of one token, best first — for homographs like душ/душа."""
        out: list[cls.Word] = []
        for parsed in cls.analyzer().parse(cls.strip_stress(token).strip().lower()):
            if parsed.tag.POS is None:
                continue
            out.append(cls._word_from_parse(token, parsed))
        return out

    @classmethod
    def lemma(cls, word: str) -> str:
        """The dictionary form of one word, stress marks and padding removed."""
        cleaned = cls.strip_stress(word).strip().lower()
        parsed = cls.analyzer().parse(cleaned)
        return parsed[0].normal_form if parsed else cleaned

    @classmethod
    def paradigm(cls, word: str, pos: frozenset[str] | None = None) -> list[WordForm]:
        """Every inflected form of ``word``, deduplicated and in dictionary order.

        Participles and gerunds are excluded: sentence sets drill the finite
        forms (conjugations, cases, genders), not the verbal adjectives.

        A bare lemma can be a homograph (``мочь`` is both the verb and a noun,
        ``том`` both a volume and a pronoun form).  ``pos`` selects the lexeme
        whose part of speech is in that set, so the caller's deck tag wins over
        pymorphy3's default reading.
        """
        parsed = cls.analyzer().parse(cls.strip_stress(word).strip().lower())
        if not parsed:
            return []
        if pos is not None:
            best = next((parse for parse in parsed if str(parse.tag.POS) in pos), None)
            if best is None:
                return []
            family = set(pos)
        else:
            best = parsed[0]
            family = {str(best.tag.POS)}
        if best.tag.POS is None:
            return []
        if family & {"INFN", "VERB"}:
            family |= {"INFN", "VERB"}
        seen: set[tuple[str, tuple[str | None, ...]]] = set()
        out: list[cls.WordForm] = []
        for form in best.lexeme:
            if form.tag.POS is None or str(form.tag.POS) not in family:
                continue
            word_form = cls.WordForm(
                text=form.word,
                pos=str(form.tag.POS),
                gender=form.tag.gender,
                number=form.tag.number,
                case=cls.CASE_FOLD.get(form.tag.case, form.tag.case) if form.tag.case else None,
                tense=form.tag.tense,
                person=form.tag.person,
                aspect=form.tag.aspect,
            )
            key = (word_form.text, word_form.signature)
            if key in seen:
                continue
            seen.add(key)
            out.append(word_form)
        return out
