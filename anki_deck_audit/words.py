"""Which vocabulary notes the owner is actually struggling with.

The deck's own ``leech`` tag is a useful prior but it travels with the shared
deck and goes stale (a card can be tagged after eight lapses and later become
easy, or a suspended card never gets the tag at all). This module ranks by
the hard evidence on the *word* cards — lapse count and the Again-rate from
the review log — and lets the caller union that with the tag.

The field names are the ``Russian Vocabulary`` model's, deliberately: this
is the one deck shape the remedy workflow understands.
"""

from __future__ import annotations

from dataclasses import dataclass

from anki_deck_audit.performance import Performance
from anki_deck_audit.pull import Pull


class Words:
    """The weak-word ranking over one deck snapshot."""

    WORD_ORDS = frozenset({0, 1})
    MIN_LAPSES = 8
    MIN_REVIEWS = 20
    HIGH_AGAIN_RATE = 0.20

    @dataclass(frozen=True)
    class Strength:
        """One vocabulary note's word-card history, already aggregated."""

        note_id: int
        word: str
        tag: str
        meaning: str
        tags: tuple[str, ...]
        word_reviews: int
        word_agains: int
        word_lapses: int
        word_cards: int
        suspended_word_cards: int

        @property
        def again_rate(self) -> float:
            return self.word_agains / self.word_reviews if self.word_reviews else 0.0

        @property
        def leech_tagged(self) -> bool:
            return "leech" in self.tags

        def struggling(
            self,
            *,
            min_lapses: int | None = None,
            min_reviews: int | None = None,
            min_rate: float | None = None,
        ) -> bool:
            min_lapses = Words.MIN_LAPSES if min_lapses is None else min_lapses
            min_reviews = Words.MIN_REVIEWS if min_reviews is None else min_reviews
            min_rate = Words.HIGH_AGAIN_RATE if min_rate is None else min_rate
            return self.word_lapses >= min_lapses or (self.word_reviews >= min_reviews and self.again_rate >= min_rate)

    def __init__(self, snapshot: Pull.DeckSnapshot) -> None:
        self.snapshot: Pull.DeckSnapshot = snapshot

    def strength(self) -> list[Words.Strength]:
        """Aggregate each note's word cards (ords 0 and 1) into one record."""
        perfs = Performance(self.snapshot).cards()
        by_note: dict[int, list[int]] = {}
        for card in self.snapshot.cards:
            if card.ord in self.WORD_ORDS:
                by_note.setdefault(card.note_id, []).append(card.id)
        out: list[Words.Strength] = []
        for note in self.snapshot.notes:
            card_ids = by_note.get(note.id, [])
            perf_entries = [perfs[card_id] for card_id in card_ids if card_id in perfs]
            out.append(
                Words.Strength(
                    note_id=note.id,
                    word=note.text("Word"),
                    tag=note.text("Tag"),
                    meaning=note.text("Meaning"),
                    tags=note.tags,
                    word_reviews=sum(entry.reviews for entry in perf_entries),
                    word_agains=sum(entry.agains for entry in perf_entries),
                    word_lapses=sum(entry.card_lapses for entry in perf_entries),
                    word_cards=len(card_ids),
                    suspended_word_cards=sum(
                        1 for card in self.snapshot.cards if card.id in card_ids and card.queue == -1
                    ),
                )
            )
        return out

    def rank(self, *, tag: str | None = "leech") -> list[Words.Strength]:
        """Words worth rewriting: ``tag``-marked notes unioned with hard evidence."""
        entries = self.strength()
        selected: dict[int, Words.Strength] = {entry.note_id: entry for entry in entries if entry.struggling()}
        if tag:
            for entry in entries:
                if tag in entry.tags:
                    selected.setdefault(entry.note_id, entry)
        return sorted(
            selected.values(),
            key=lambda entry: (-entry.word_lapses, -entry.again_rate, entry.word),
        )
