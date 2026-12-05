"""Weak-word ranking — tag unioned with hard word-card evidence."""

from __future__ import annotations

from anki_deck_audit.pull import Pull
from anki_deck_audit.words import Words


def note(note_id: int, word: str, *, tags: tuple[str, ...] = ()) -> Pull.Note:
    return Pull.Note(
        id=note_id,
        model_name="Russian Vocabulary",
        tags=tags,
        fields={"Word": word, "Tag": "v", "Meaning": "meaning", "First Exs": "Пример."},
    )


def card(card_id: int, note_id: int, *, ordinal: int = 0, lapses: int = 0, reps: int = 0, queue: int = 2) -> Pull.Card:
    return Pull.Card(
        id=card_id,
        note_id=note_id,
        model_name="Russian Vocabulary",
        deck_name="D",
        queue=queue,
        card_type=2,
        reps=reps,
        lapses=lapses,
        interval=10,
        due=0,
        left=0,
        ord=ordinal,
    )


def review(card_id: int, button: int = 3) -> Pull.Review:
    return Pull.Review(
        time=1,
        card_id=card_id,
        button=button,
        new_interval=1,
        prev_interval=0,
        duration=100,
        review_type=0,
    )


def test_word_strength_aggregates_both_word_cards() -> None:
    snapshot = Pull.DeckSnapshot(
        deck_name="D",
        notes=[note(1, "слово")],
        cards=[card(10, 1, ordinal=0, lapses=3), card(11, 1, ordinal=1, lapses=4, queue=-1)],
        reviews=[review(10, Pull.BUTTON_AGAIN), review(10), review(11)],
    )
    entry = Words(snapshot).strength()[0]
    assert entry.word_lapses == 7
    assert entry.word_reviews == 3
    assert entry.word_agains == 1
    assert entry.again_rate == 1 / 3
    assert entry.suspended_word_cards == 1


def test_rank_unions_leech_tag_with_lapse_evidence() -> None:
    snapshot = Pull.DeckSnapshot(
        deck_name="D",
        notes=[
            note(1, "трудное", tags=()),
            note(2, "помеченное", tags=("leech",)),
            note(3, "лёгкое", tags=()),
        ],
        cards=[
            card(10, 1, lapses=9, reps=20),
            card(11, 2, lapses=1, reps=5),
            card(12, 3, lapses=0, reps=5),
        ],
        reviews=[review(10), review(11), review(12)],
    )
    ranked = Words(snapshot).rank()
    assert [entry.note_id for entry in ranked] == [1, 2]
    assert ranked[0].word == "трудное"
    assert ranked[1].leech_tagged


def test_high_again_rate_qualifies_without_lapses() -> None:
    snapshot = Pull.DeckSnapshot(
        deck_name="D",
        notes=[note(1, "частое")],
        cards=[card(10, 1, lapses=0, reps=30)],
        reviews=[review(10, Pull.BUTTON_AGAIN) for _ in range(10)] + [review(10) for _ in range(20)],
    )
    assert Words(snapshot).rank()[0].note_id == 1


def test_rank_can_disable_the_tag() -> None:
    snapshot = Pull.DeckSnapshot(
        deck_name="D",
        notes=[note(1, "помеченное", tags=("leech",))],
        cards=[card(10, 1)],
        reviews=[],
    )
    assert Words(snapshot).rank(tag=None) == []
