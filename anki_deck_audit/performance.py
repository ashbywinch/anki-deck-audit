"""Per-card and per-combination performance from review logs and card state.

FSRS context: AnkiConnect never exposes `stability`/`difficulty` here, so
the meaningful signals are the Again-rate computed from the raw review log
(scheduler-independent), the lapse count, and the current interval. A card
counts as a leech when its lapse count is high or its Again-rate stays
high across enough reviews.
"""

from __future__ import annotations

import statistics
from collections import Counter
from dataclasses import dataclass
from typing import TypedDict

from anki_deck_audit.coverage import Coverage
from anki_deck_audit.morphology import Morphology
from anki_deck_audit.pull import Pull


class Performance:
    """Review-log metrics for one deck snapshot."""

    MIN_REVIEWS_FOR_RATE = 4
    HIGH_AGAIN_RATE = 0.3
    LEECH_LAPSE_COUNT = 8

    @dataclass(frozen=True)
    class CardPerf:
        card_id: int
        note_id: int
        reviews: int
        agains: int
        card_lapses: int
        interval_days: int
        reps: int

        @property
        def again_rate(self) -> float:
            return self.agains / self.reviews if self.reviews else 0.0

        @property
        def leech(self) -> bool:
            return self.card_lapses >= Performance.LEECH_LAPSE_COUNT or (
                self.reviews >= Performance.MIN_REVIEWS_FOR_RATE and self.again_rate >= Performance.HIGH_AGAIN_RATE
            )

    class CardPerfs(dict[int, "Performance.CardPerf"]):
        """Card id -> aggregated performance."""

    @dataclass
    class DeckPerf:
        deck_name: str
        cards: int
        reviewed_cards: int
        leech_cards: int
        total_reviews: int
        total_agains: int

        @property
        def overall_again_rate(self) -> float:
            return self.total_agains / self.total_reviews if self.total_reviews else 0.0

    @dataclass
    class ComboPerf:
        axis: str
        combo: str
        notes: int
        cards: int
        reviews: int
        agains: int
        leeches: int

        @property
        def again_rate(self) -> float:
            return self.agains / self.reviews if self.reviews else 0.0

    class Combos(list["Performance.ComboPerf"]):
        """The (axis, combination) performance rows."""

    class Metrics(TypedDict):
        median_again_rate: float
        weak_card_share: float

    def __init__(self, snapshot: Pull.DeckSnapshot) -> None:
        self.snapshot: Pull.DeckSnapshot = snapshot

    def cards(self) -> CardPerfs:
        """Review history per card, joined with current card state."""
        totals: Counter[int] = Counter()
        agains: Counter[int] = Counter()
        for review in self.snapshot.reviews:
            totals[review.card_id] += 1
            if review.button == Pull.BUTTON_AGAIN:
                agains[review.card_id] += 1
        out = Performance.CardPerfs()
        for card in self.snapshot.cards:
            out[card.id] = Performance.CardPerf(
                card_id=card.id,
                note_id=card.note_id,
                reviews=totals.get(card.id, 0),
                agains=agains.get(card.id, 0),
                card_lapses=card.lapses,
                interval_days=card.interval,
                reps=card.reps,
            )
        return out

    def deck(self, perfs: CardPerfs) -> DeckPerf:
        reviewed = [perf for perf in perfs.values() if perf.reviews > 0]
        return Performance.DeckPerf(
            deck_name=self.snapshot.deck_name,
            cards=len(self.snapshot.cards),
            reviewed_cards=len(reviewed),
            leech_cards=sum(1 for perf in reviewed if perf.leech),
            total_reviews=sum(perf.reviews for perf in reviewed),
            total_agains=sum(perf.agains for perf in reviewed),
        )

    @classmethod
    def _median_again_rate(cls, perfs: CardPerfs) -> float:
        rates = [entry.again_rate for entry in perfs.values() if entry.reviews >= cls.MIN_REVIEWS_FOR_RATE]
        return statistics.median(rates) if rates else 0.0

    @classmethod
    def _weak_card_share(cls, perfs: CardPerfs) -> float:
        seasoned = [entry for entry in perfs.values() if entry.reviews >= cls.MIN_REVIEWS_FOR_RATE]
        if not seasoned:
            return 0.0
        return sum(1 for entry in seasoned if entry.again_rate >= cls.HIGH_AGAIN_RATE) / len(seasoned)

    def metrics(self, perfs: CardPerfs) -> Metrics:
        """Secondary metrics for the summary table (median rate, weak share)."""
        return Performance.Metrics(
            median_again_rate=self._median_again_rate(perfs),
            weak_card_share=self._weak_card_share(perfs),
        )

    def combos(self, perfs: CardPerfs, coverage: Coverage.DeckCoverage) -> Combos:
        """Aggregate review outcomes per (axis, combination)."""
        out = Performance.Combos()
        for axis, by_combo in coverage.combo_notes.items():
            for combo, note_ids in by_combo.items():
                cards = [card for note_id in note_ids for card in self.snapshot.cards_for_note(note_id)]
                card_perfs = [perfs[card.id] for card in cards if card.id in perfs]
                out.append(
                    Performance.ComboPerf(
                        axis=axis,
                        combo=combo,
                        notes=len(note_ids),
                        cards=len(card_perfs),
                        reviews=sum(perf.reviews for perf in card_perfs),
                        agains=sum(perf.agains for perf in card_perfs),
                        leeches=sum(1 for perf in card_perfs if perf.leech),
                    )
                )
        return Performance.Combos(sorted(out, key=lambda combo: (-combo.again_rate, -combo.reviews)))

    @staticmethod
    def note_text(note: Pull.Note) -> str:
        """Front/back preview of a note for report tables (HTML stripped)."""
        front = Morphology.clean_text(note.text("Front")).replace("\n", " ")
        back = Morphology.clean_text(note.text("Back")).replace("\n", " ")
        return f"{front[:48]} → {back[:48]}" if back else front[:96]
