"""Pull/cache tests — deck expansion and snapshot round-trips."""

from __future__ import annotations

from pathlib import Path
from typing import Any, override

from pyfakefs.fake_filesystem import FakeFilesystem

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.pull import Pull


def test_leaf_decks_drop_parents() -> None:
    names = ["A", "A::B", "A::B::C", "D", "D::E", "F"]
    assert Pull.leaf_decks(names) == ["A::B::C", "D::E", "F"]


def test_expand_roots_matches_subtrees() -> None:
    names = ["A", "A::B", "A::B::C", "D", "D::E"]
    assert Pull.expand_roots(names, ["A"]) == ["A::B::C"]
    assert Pull.expand_roots(names, ["A::B"]) == ["A::B::C"]
    assert Pull.expand_roots(names, ["D"]) == ["D::E"]
    assert Pull.expand_roots(names, ["Nope"]) == []


class FamilyClient(AnkiConnect):
    """One note whose cards live in different decks, as the vocabulary deck does."""

    def __init__(self) -> None:
        super().__init__("http://fake.invalid")

    @override
    def notes_info(self, notes: list[int]) -> list[dict[str, Any]]:
        return [
            {
                "noteId": note,
                "modelName": "Russian Vocabulary",
                "tags": ["leech"],
                "fields": {"Word": {"value": "вода́"}},
            }
            for note in notes
        ]

    @override
    def find_cards(self, query: str) -> list[int]:
        return [10, 11]

    @override
    def cards_info(self, cards: list[int]) -> list[dict[str, Any]]:
        return [
            {
                "cardId": card,
                "note": 1,
                "modelName": "Russian Vocabulary",
                "deckName": "A" if card == 10 else "B",
                "queue": 2,
                "type": 2,
                "reps": 3,
                "lapses": 1,
                "interval": 4,
                "due": 0,
                "left": 0,
                "ord": 0 if card == 10 else 2,
            }
            for card in cards
        ]

    @override
    def reviews_of_cards(self, cards: list[int]) -> dict[int, list[dict[str, Any]]]:
        return {
            10: [
                {
                    "id": 99,
                    "usn": 0,
                    "ease": Pull.BUTTON_AGAIN,
                    "ivl": 1,
                    "lastIvl": 2,
                    "factor": 2500,
                    "time": 3000,
                    "type": 1,
                }
            ]
        }


def test_pull_note_family_collects_cards_across_decks() -> None:
    snapshot = Pull(FamilyClient()).note_family([1], "Words")
    assert snapshot.deck_name == "Words"
    assert snapshot.note_index[1].text("Word") == "вода́"
    assert {card.deck_name for card in snapshot.cards} == {"A", "B"}
    assert {card.ord for card in snapshot.cards} == {0, 2}
    assert snapshot.reviews_for_card(10)[0].button == Pull.BUTTON_AGAIN


def test_snapshot_cache_round_trip(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    snapshot = Pull.DeckSnapshot(
        deck_name="D",
        notes=[Pull.Note(id=1, model_name="Basic", tags=("tag",), fields={"Front": "F"})],
        cards=[
            Pull.Card(
                id=10,
                note_id=1,
                model_name="Basic",
                deck_name="D",
                queue=2,
                card_type=2,
                reps=1,
                lapses=0,
                interval=5,
                due=0,
                left=0,
            )
        ],
        reviews=[
            Pull.Review(
                time=10,
                card_id=10,
                button=Pull.BUTTON_AGAIN,
                new_interval=0,
                prev_interval=0,
                duration=1,
                review_type=0,
            )
        ],
    )
    path = tmp_path / "cache.json"
    Pull.save({"D": snapshot}, path)
    loaded = Pull.load(path)
    restored = loaded["D"]
    assert restored.deck_name == "D"
    assert restored.note_index[1].tags == ("tag",)
    assert restored.notes == snapshot.notes
    assert restored.cards == snapshot.cards
    assert restored.reviews == snapshot.reviews
    assert restored.reviews_for_card(10)[0].button == Pull.BUTTON_AGAIN
