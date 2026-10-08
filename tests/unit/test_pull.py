"""Pull/cache tests — deck expansion and snapshot round-trips."""

from __future__ import annotations

from pathlib import Path

from anki_deck_audit.pull import (
    BUTTON_AGAIN,
    Card,
    DeckSnapshot,
    Note,
    Review,
    expand_roots,
    leaf_decks,
    load_snapshots,
    save_snapshots,
)


def test_leaf_decks_drop_parents() -> None:
    names = ["A", "A::B", "A::B::C", "D", "D::E", "F"]
    assert leaf_decks(names) == ["A::B::C", "D::E", "F"]


def test_expand_roots_matches_subtrees() -> None:
    names = ["A", "A::B", "A::B::C", "D", "D::E"]
    assert expand_roots(names, ["A"]) == ["A::B::C"]
    assert expand_roots(names, ["A::B"]) == ["A::B::C"]
    assert expand_roots(names, ["D"]) == ["D::E"]
    assert expand_roots(names, ["Nope"]) == []


def test_snapshot_cache_round_trip(tmp_path: Path) -> None:
    snapshot = DeckSnapshot(
        deck_name="D",
        notes=[Note(id=1, model_name="Basic", tags=("tag",), fields={"Front": "F"})],
        cards=[
            Card(
                id=10, note_id=1, model_name="Basic", deck_name="D", queue=2,
                card_type=2, reps=1, lapses=0, interval=5, due=0, left=0,
            )
        ],
        reviews=[
            Review(time=10, card_id=10, button=BUTTON_AGAIN, new_interval=0, prev_interval=0, duration=1, review_type=0)
        ],
    )
    path = tmp_path / "cache.json"
    save_snapshots({"D": snapshot}, path)
    loaded = load_snapshots(path)
    restored = loaded["D"]
    assert restored.deck_name == "D"
    assert restored.note_index[1].tags == ("tag",)
    assert restored.notes == snapshot.notes
    assert restored.cards == snapshot.cards
    assert restored.reviews == snapshot.reviews
    assert restored.reviews_for_card(10)[0].button == BUTTON_AGAIN