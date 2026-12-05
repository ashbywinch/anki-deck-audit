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

from anki_deck_audit.dictionary import Dictionary
from anki_deck_audit.mining import (
    Candidate,
    Evidence,
    content_reading,
    headword_lemma,
    tokenize,
)
from anki_deck_audit.pull import Card, DeckSnapshot
from anki_deck_audit.sentences import free_slots

LOW_INTERVAL_DAYS = 200
_DUMMY = Evidence(mining_note_id=0, ru="", en="", form="", candidates=0, chars=0, words=0)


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


_TAG_POS = {
    "adv": "ADVB",
    "part": "PRCL",
    "prep": "PREP",
    "conj": "CONJ",
    "interj": "INTJ",
    "num": "NUMR",
}


def _reading(word: str, tag: str) -> tuple[str, str | None]:
    if tag in _TAG_POS:
        return _TAG_POS[tag], None
    if tag in {"nm", "nf", "nn", "nc", "n-", "n"}:
        return "NOUN", {"nm": "masc", "nf": "femn", "nn": "neut"}.get(tag)
    if tag == "v":
        return "INFN", None
    if tag in {"a", "a, n-"}:
        return "ADJF", None
    for token in tokenize(word):
        reading = content_reading(token)
        if reading is not None:
            return reading.pos, reading.gender
    return "NOUN", None


def _is_low_card(card: Card, max_interval: int) -> bool:
    """A card the owner has not settled: suspended, never reviewed, or low."""
    return card.queue < 0 or card.reps == 0 or card.interval >= max_interval


def select_low_words(
    snapshot: DeckSnapshot,
    dictionary: Dictionary,
    *,
    max_interval: int = LOW_INTERVAL_DAYS,
) -> list[LowWord]:
    """Active, reviewed listening word cards below the interval cutoff."""
    out: list[LowWord] = []
    for note in snapshot.notes:
        cards = [card for card in snapshot.cards_for_note(note.id) if card.ord == 0]
        if not cards:
            continue
        card = max(cards, key=lambda item: item.interval)
        if _is_low_card(card, max_interval):
            continue
        word = note.text("Word").strip()
        tag = note.text("Tag").strip()
        lemma = headword_lemma(word, tag)
        if not lemma:
            continue
        pos, reading_gender = _reading(word, tag)
        entry = dictionary.lookup(lemma)
        gender = (entry.gender if entry else None) or reading_gender
        examples = sum(1 for name in ("First Exs", "Second Exs", "Third Exs", "Fourth Exs") if note.text(name).strip())
        out.append(
            LowWord(
                note_id=note.id,
                word=word,
                lemma=lemma,
                tag=tag,
                pos=pos,
                gender=gender,
                meaning=note.text("Meaning"),
                interval=card.interval,
                reps=card.reps,
                lapses=card.lapses,
                queue=card.queue,
                free_slots=len(free_slots(note.fields)),
                existing_examples=examples,
            )
        )
    return sorted(out, key=lambda item: (item.interval, item.lemma))


def to_candidate(low: LowWord) -> Candidate:
    return Candidate(
        lemma=low.lemma,
        word=low.word,
        pos=low.pos,
        gender=low.gender,
        tag=low.tag,
        meaning=low.meaning,
        classification="WEAK",
        note_ids=(low.note_id,),
        interval=low.interval,
        reps=low.reps,
        lapses=low.lapses,
        queue=low.queue,
        related=(),
        evidence=(_DUMMY,),
        best=_DUMMY,
        needs_authored_first=False,
        existing_examples=low.existing_examples,
        free_slots=low.free_slots,
        target_note_id=low.note_id,
    )
