"""Card-routing and release operations work against a fake collection."""

from __future__ import annotations

from pathlib import Path

from anki_deck_audit.commands.route_word_deck import route_word_deck
from anki_deck_audit.commands.unsuspend_new_words import unsuspend_new_words


class FakeClient:
    def __init__(self) -> None:
        self.moved: dict[str, list[int]] = {}
        self.released: list[int] = []
        self.exported: list[Path] = []

    def find_cards(self, query: str) -> list[int]:
        return [1, 2, 3, 4, 5]

    def cards_info(self, ids: list[int]) -> list[dict]:
        return [
            {
                "cardId": 1,
                "note": 1,
                "ord": 0,
                "deckName": "words",
                "queue": -1,
                "reps": 0,
                "fields": {"Word": {"value": "куст"}},
            },
            {
                "cardId": 2,
                "note": 1,
                "ord": 4,
                "deckName": "words",
                "queue": 0,
                "reps": 0,
                "fields": {"Length 2": {"value": "20"}},
            },
            {
                "cardId": 3,
                "note": 1,
                "ord": 6,
                "deckName": "words",
                "queue": -1,
                "reps": 2,
                "fields": {"Length 3": {"value": "50"}},
            },
            {
                "cardId": 4,
                "note": 1,
                "ord": 0,
                "deckName": "words",
                "queue": 0,
                "reps": 0,
                "fields": {"Word": {"value": "куст"}},
            },
            {
                "cardId": 5,
                "note": 1,
                "ord": 99,
                "deckName": "words",
                "queue": 0,
                "reps": 0,
                "fields": {},
            },
        ]

    def export_package(self, deck: str, path: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(b"backup")
        self.exported.append(Path(path))

    def change_deck(self, cards: list[int], deck: str) -> None:
        self.moved.setdefault(deck, []).extend(cards)

    def set_card_queue(self, card: int, queue: int) -> bool:
        self.released.append(card)
        return True


def test_route_moves_sentence_and_speaking_word_cards(tmp_path: Path) -> None:
    client = FakeClient()
    manifest = tmp_path / "route.json"
    assert (
        route_word_deck(
            client=client,
            dry_run=False,
            backup_dir=tmp_path / "backups",
            manifest=manifest,
        )
        == 0
    )
    assert client.moved
    assert manifest.exists()
    assert "unknown ordinal" in manifest.read_text(encoding="utf-8")


def test_unsuspend_releases_only_never_seen_cards(tmp_path: Path) -> None:
    client = FakeClient()
    manifest = tmp_path / "unsuspend.json"
    assert (
        unsuspend_new_words(
            client=client,
            dry_run=False,
            backup_dir=tmp_path / "backups",
            manifest=manifest,
        )
        == 0
    )
    assert client.released == [1]
    assert manifest.exists()
