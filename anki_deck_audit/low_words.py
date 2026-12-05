"""Low-stability vocabulary cards — the sentence-remedy population.

This is the 514-word remedy's continuation, not Sentence Mining.  A word is
selected when its listening word card is active, has been reviewed, and its
interval is below the cutoff.  The authoring/apply path is shared with the
mining batch because the output shape is identical: fill the empty example
slots, then suspend the listening word card so the sentences carry the
learning load.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

from anki_deck_audit.dictionary import Dictionary
from anki_deck_audit.mining import (
    Candidate,
    Evidence,
    content_reading,
    headword_lemma,
    tokenize,
)
from anki_deck_audit.pull import Pull
from anki_deck_audit.sentences import Sentences


class LowWords:
    """The low-stability selection over one snapshot and dictionary."""

    LOW_INTERVAL_DAYS = 200
    TAG_POS = {
        "adv": "ADVB",
        "part": "PRCL",
        "prep": "PREP",
        "conj": "CONJ",
        "interj": "INTJ",
        "num": "NUMR",
    }
    DUMMY = Evidence(mining_note_id=0, ru="", en="", form="", candidates=0, chars=0, words=0)

    @dataclass(frozen=True)
    class LowWord:
        note_id: int
        word: str
        lemma: str
        tag: str
        pos: str
        gender: str | None
        meaning: str
        interval: int
        reps: int
        lapses: int
        queue: int
        free_slots: int
        existing_examples: int

        def to_candidate(self) -> Candidate:
            return Candidate(
                lemma=self.lemma,
                word=self.word,
                pos=self.pos,
                gender=self.gender,
                tag=self.tag,
                meaning=self.meaning,
                classification="WEAK",
                note_ids=(self.note_id,),
                interval=self.interval,
                reps=self.reps,
                lapses=self.lapses,
                queue=self.queue,
                related=(),
                evidence=(LowWords.DUMMY,),
                best=LowWords.DUMMY,
                needs_authored_first=False,
                existing_examples=self.existing_examples,
                free_slots=self.free_slots,
                target_note_id=self.note_id,
            )

    class Selection(list["LowWords.LowWord"]):
        """The selected low-stability words."""

    class Reading(NamedTuple):
        pos: str
        gender: str | None

    def __init__(
        self,
        snapshot: Pull.DeckSnapshot,
        dictionary: Dictionary,
        *,
        max_interval: int = LOW_INTERVAL_DAYS,
    ) -> None:
        self.snapshot: Pull.DeckSnapshot = snapshot
        self.dictionary: Dictionary = dictionary
        self.max_interval: int = max_interval

    @classmethod
    def _reading(cls, word: str, tag: str) -> Reading:
        if tag in cls.TAG_POS:
            return cls.Reading(pos=cls.TAG_POS[tag], gender=None)
        if tag in {"nm", "nf", "nn", "nc", "n-", "n"}:
            return cls.Reading(pos="NOUN", gender={"nm": "masc", "nf": "femn", "nn": "neut"}.get(tag))
        if tag == "v":
            return cls.Reading(pos="INFN", gender=None)
        if tag in {"a", "a, n-"}:
            return cls.Reading(pos="ADJF", gender=None)
        for token in tokenize(word):
            reading = content_reading(token)
            if reading is not None:
                return cls.Reading(pos=reading.pos, gender=reading.gender)
        return cls.Reading(pos="NOUN", gender=None)

    @staticmethod
    def _is_low_card(card: Pull.Card, max_interval: int) -> bool:
        """A card the owner has not settled: suspended, never reviewed, or low."""
        return card.queue < 0 or card.reps == 0 or card.interval >= max_interval

    def select(self) -> Selection:
        """Active, reviewed listening word cards below the interval cutoff."""
        out = LowWords.Selection()
        for note in self.snapshot.notes:
            cards = [card for card in self.snapshot.cards_for_note(note.id) if card.ord == 0]
            if not cards:
                continue
            card = max(cards, key=lambda item: item.interval)
            if self._is_low_card(card, self.max_interval):
                continue
            word = note.text("Word").strip()
            tag = note.text("Tag").strip()
            lemma = headword_lemma(word, tag)
            if not lemma:
                continue
            reading = self._reading(word, tag)
            entry = self.dictionary.lookup(lemma)
            gender = (entry.gender if entry else None) or reading.gender
            examples = sum(
                1 for name in ("First Exs", "Second Exs", "Third Exs", "Fourth Exs") if note.text(name).strip()
            )
            out.append(
                LowWords.LowWord(
                    note_id=note.id,
                    word=word,
                    lemma=lemma,
                    tag=tag,
                    pos=reading.pos,
                    gender=gender,
                    meaning=note.text("Meaning"),
                    interval=card.interval,
                    reps=card.reps,
                    lapses=card.lapses,
                    queue=card.queue,
                    free_slots=len(Sentences.free_slots(note.fields)),
                    existing_examples=examples,
                )
            )
        return LowWords.Selection(sorted(out, key=lambda item: (item.interval, item.lemma)))
