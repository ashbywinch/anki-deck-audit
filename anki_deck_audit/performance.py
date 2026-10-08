"""Per-card and per-combination performance from review logs and card state.

FSRS context: AnkiConnect never exposes `stability`/`difficulty` here, so
the meaningful signals are the Again-rate computed from the raw review log
(scheduler-independent), the lapse count, and the current interval. A card
counts as a leech when its lapse count is high or its Again-rate stays
high across enough reviews.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass

from anki_deck_audit.coverage import DeckCoverage
from anki_deck_audit.morph import clean_text
from anki_deck_audit.pull import BUTTON_AGAIN, DeckSnapshot, Note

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
        return self.card_lapses >= LEECH_LAPSE_COUNT or (
            self.reviews >= MIN_REVIEWS_FOR_RATE and self.again_rate >= HIGH_AGAIN_RATE
        )


def card_performance(snapshot: DeckSnapshot) -> dict[int, CardPerf]:
    """Review history per card, joined with current card state."""
    counts: dict[int, tuple[int, int]] = {}
    for review in snapshot.reviews:
        total, agains = counts.get(review.card_id, (0, 0))
        counts[review.card_id] = (total + 1, agains + (1 if review.button == BUTTON_AGAIN else 0))
    out: dict[int, CardPerf] = {}
    for card in snapshot.cards:
        total, agains = counts.get(card.id, (0, 0))
        out[card.id] = CardPerf(
            card_id=card.id,
            note_id=card.note_id,
            reviews=total,
            agains=agains,
            card_lapses=card.lapses,
            interval_days=card.interval,
            reps=card.reps,
        )
    return out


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


def deck_performance(snapshot: DeckSnapshot, perfs: dict[int, CardPerf]) -> DeckPerf:
    reviewed = [p for p in perfs.values() if p.reviews > 0]
    return DeckPerf(
        deck_name=snapshot.deck_name,
        cards=len(snapshot.cards),
        reviewed_cards=len(reviewed),
        leech_cards=sum(1 for p in reviewed if p.leech),
        total_reviews=sum(p.reviews for p in reviewed),
        total_agains=sum(p.agains for p in reviewed),
    )
def _median_again_rate(perfs: dict[int, CardPerf]) -> float:
    rates = [entry.again_rate for entry in perfs.values() if entry.reviews >= MIN_REVIEWS_FOR_RATE]
    return statistics.median(rates) if rates else 0.0


def _weak_card_share(perfs: dict[int, CardPerf]) -> float:
    seasoned = [entry for entry in perfs.values() if entry.reviews >= MIN_REVIEWS_FOR_RATE]
    if not seasoned:
        return 0.0
    return sum(1 for entry in seasoned if entry.again_rate >= HIGH_AGAIN_RATE) / len(seasoned)


def deck_metrics(perfs: dict[int, CardPerf]) -> dict[str, float]:
    """Secondary metrics for the summary table (median rate, weak share)."""
    return {
        "median_again_rate": _median_again_rate(perfs),
        "weak_card_share": _weak_card_share(perfs),
    }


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


def combo_performance(
    snapshot: DeckSnapshot, perfs: dict[int, CardPerf], coverage: DeckCoverage
) -> list[ComboPerf]:
    """Aggregate review outcomes per (axis, combination)."""
    out: list[ComboPerf] = []
    for axis, by_combo in coverage.combo_notes.items():
        for combo, note_ids in by_combo.items():
            cards = [card for note_id in note_ids for card in snapshot.cards_for_note(note_id)]
            card_perfs = [perfs[card.id] for card in cards if card.id in perfs]
            out.append(
                ComboPerf(
                    axis=axis,
                    combo=combo,
                    notes=len(note_ids),
                    cards=len(card_perfs),
                    reviews=sum(p.reviews for p in card_perfs),
                    agains=sum(p.agains for p in card_perfs),
                    leeches=sum(1 for p in card_perfs if p.leech),
                )
            )
    return sorted(out, key=lambda c: (-c.again_rate, -c.reviews))


def note_text(note: Note) -> str:
    """Front/back preview of a note for report tables (HTML stripped)."""
    front = clean_text(note.text("Front")).replace("\n", " ")
    back = clean_text(note.text("Back")).replace("\n", " ")
    return f"{front[:48]} → {back[:48]}" if back else front[:96]