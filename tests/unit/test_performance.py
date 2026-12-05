"""Performance computation tests — fixture snapshots, no Anki connection."""

from __future__ import annotations

from anki_deck_audit.coverage import analyze_deck
from anki_deck_audit.performance import (
    CardPerf,
    card_performance,
    combo_performance,
    deck_performance,
    note_text,
)
from anki_deck_audit.pull import BUTTON_AGAIN, Card, DeckSnapshot, Note, Review

DECK = "_Русский Язык::Говорение::Род"


def card(card_id: int, note_id: int, *, lapses: int = 0, reps: int = 0, interval: int = 0) -> Card:
    return Card(
        id=card_id,
        note_id=note_id,
        model_name="Basic",
        deck_name=DECK,
        queue=2,
        card_type=2,
        reps=reps,
        lapses=lapses,
        interval=interval,
        due=0,
        left=0,
    )


def review(card_id: int, button: int) -> Review:
    return Review(
        time=1,
        card_id=card_id,
        button=button,
        new_interval=1,
        prev_interval=0,
        duration=1000,
        review_type=0,
    )


def note(note_id: int, front: str, back: str) -> Note:
    return Note(id=note_id, model_name="Basic", tags=(), fields={"Front": front, "Back": back})


def test_leech_flags_from_lapse_count() -> None:
    entry = CardPerf(card_id=1, note_id=1, reviews=1, agains=0, card_lapses=8, interval_days=10, reps=1)
    assert entry.leech


def test_leech_flags_from_high_again_rate() -> None:
    entry = CardPerf(card_id=1, note_id=1, reviews=10, agains=5, card_lapses=0, interval_days=10, reps=10)
    assert entry.leech
    assert entry.again_rate == 0.5


def test_fresh_card_is_not_a_leech() -> None:
    entry = CardPerf(card_id=1, note_id=1, reviews=0, agains=0, card_lapses=0, interval_days=0, reps=0)
    assert not entry.leech


def test_card_performance_totals_review_history() -> None:
    snapshot = DeckSnapshot(
        deck_name=DECK,
        notes=[note(1, "The tall man spoke.", "Высокий мужчина говорил.")],
        cards=[card(10, 1)],
        reviews=[review(10, BUTTON_AGAIN), review(10, 3), review(10, 3)],
    )
    perfs = card_performance(snapshot)
    entry = perfs[10]
    assert entry.reviews == 3
    assert entry.agains == 1
    assert entry.again_rate == 1 / 3


def test_deck_performance_counts_reviewed_cards() -> None:
    snapshot = DeckSnapshot(
        deck_name=DECK,
        notes=[note(1, "The tall man spoke.", "Высокий мужчина говорил.")],
        cards=[card(10, 1), card(11, 1)],
        reviews=[review(10, 3), review(10, 3)],
    )
    perf = deck_performance(snapshot, card_performance(snapshot))
    assert perf.reviewed_cards == 1
    assert perf.total_reviews == 2
    assert perf.total_agains == 0


def test_combo_performance_aggregates_across_notes() -> None:
    notes = [
        note(1, "The tall man spoke.", "Высокий мужчина говорил."),
        note(2, "The tall man talked.", "Высокий мужчина говорил."),
        note(3, "The beautiful girl sang.", "Красивая девушка пела."),
    ]
    snapshot = DeckSnapshot(
        deck_name=DECK,
        notes=notes,
        cards=[card(10, 1), card(11, 2), card(12, 3)],
        reviews=[review(10, BUTTON_AGAIN), review(11, 3), review(12, 3)],
    )
    coverage = analyze_deck(DECK, notes)
    combos = combo_performance(snapshot, card_performance(snapshot), coverage)
    masc = next(entry for entry in combos if entry.axis == "adj" and entry.combo == "masc/sing")
    assert masc.notes == 2
    assert masc.cards == 2
    assert masc.reviews == 2
    assert masc.agains == 1


def test_note_text_strips_html() -> None:
    raw = note(1, "<b>&#x27;hi&#x27;</b>", "Привет")
    assert "'hi'" in note_text(raw)
