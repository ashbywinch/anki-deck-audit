"""Deck snapshots: notes, cards, and review logs pulled from Anki.

A snapshot is the single input to every analysis: fetched once, cached as
JSON under ``data/``, reused across runs with ``--no-refresh``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from anki_deck_audit.ankiconnect import AnkiConnect

BUTTON_AGAIN = 1
_NOTE_QUERY_CHUNK = 100
_CARD_QUERY_CHUNK = 200


@dataclass(frozen=True)
class Note:
    id: int
    model_name: str
    tags: tuple[str, ...]
    fields: dict[str, str]

    def text(self, name: str) -> str:
        return self.fields.get(name, "")


@dataclass(frozen=True)
class Card:
    id: int
    note_id: int
    model_name: str
    deck_name: str
    queue: int
    card_type: int
    reps: int
    lapses: int
    interval: int
    due: int
    left: int

    @classmethod
    def from_info(cls, info: dict[str, Any]) -> Card:
        return cls(
            id=info["cardId"],
            note_id=info["note"],
            model_name=info["modelName"],
            deck_name=info["deckName"],
            queue=info["queue"],
            card_type=info["type"],
            reps=info["reps"],
            lapses=info["lapses"],
            interval=info["interval"],
            due=info["due"],
            left=info["left"],
        )


@dataclass(frozen=True)
class Review:
    time: int
    card_id: int
    button: int
    new_interval: int
    prev_interval: int
    duration: int
    review_type: int

    @classmethod
    def from_row(cls, row: list[Any]) -> Review:
        return cls(
            time=int(row[0]),
            card_id=int(row[1]),
            button=int(row[3]),
            new_interval=int(row[4]),
            prev_interval=int(row[5]),
            duration=int(row[7]),
            review_type=int(row[8]),
        )


@dataclass
class DeckSnapshot:
    """Everything pulled for one leaf deck."""

    deck_name: str
    notes: list[Note] = field(default_factory=list)
    cards: list[Card] = field(default_factory=list)
    reviews: list[Review] = field(default_factory=list)
    note_index: dict[int, Note] = field(default_factory=dict)
    card_index: dict[int, Card] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.note_index = {note.id: note for note in self.notes}
        self.card_index = {card.id: card for card in self.cards}

    def cards_for_note(self, note_id: int) -> list[Card]:
        return [card for card in self.cards if card.note_id == note_id]

    def reviews_for_card(self, card_id: int) -> list[Review]:
        return [review for review in self.reviews if review.card_id == card_id]

    def reviewed_card_count(self) -> int:
        reviewed = {review.card_id for review in self.reviews}
        return len(reviewed)

    def to_dict(self) -> dict[str, Any]:
        return {
            "deck_name": self.deck_name,
            "notes": [
                {"id": n.id, "model_name": n.model_name, "tags": list(n.tags), "fields": n.fields}
                for n in self.notes
            ],
            "cards": [
                {
                    "id": c.id,
                    "note_id": c.note_id,
                    "model_name": c.model_name,
                    "deck_name": c.deck_name,
                    "queue": c.queue,
                    "card_type": c.card_type,
                    "reps": c.reps,
                    "lapses": c.lapses,
                    "interval": c.interval,
                    "due": c.due,
                    "left": c.left,
                }
                for c in self.cards
            ],
            "reviews": [
                {
                    "time": r.time,
                    "card_id": r.card_id,
                    "button": r.button,
                    "new_interval": r.new_interval,
                    "prev_interval": r.prev_interval,
                    "duration": r.duration,
                    "review_type": r.review_type,
                }
                for r in self.reviews
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DeckSnapshot:
        return cls(
            deck_name=data["deck_name"],
            notes=[
                Note(id=n["id"], model_name=n["model_name"], tags=tuple(n["tags"]), fields=n["fields"])
                for n in data["notes"]
            ],
            cards=[Card(**{k: c[k] for k in Card.__dataclass_fields__}) for c in data["cards"]],
            reviews=[Review(**{k: r[k] for k in Review.__dataclass_fields__}) for r in data["reviews"]],
        )


def leaf_decks(deck_names: list[str]) -> list[str]:
    """Decks that are not the parent of another deck (no ``::`` descendants)."""
    names = set(deck_names)
    return sorted(d for d in names if not any(d != other and other.startswith(f"{d}::") for other in names))


def expand_roots(deck_names: list[str], roots: list[str]) -> list[str]:
    """Leaf decks whose name equals a root or starts with ``root + "::"``."""
    matching = [d for d in deck_names if any(d == root or d.startswith(f"{root}::") for root in roots)]
    return leaf_decks(matching)


def _chunked(items: list[int], size: int) -> list[list[int]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def pull_decks(client: AnkiConnect, decks: list[str]) -> dict[str, DeckSnapshot]:
    """Pull notes, cards, and the full review log for each leaf deck."""
    snapshots: dict[str, DeckSnapshot] = {}
    for deck in decks:
        note_ids = client.find_notes(f'deck:"{deck}"')
        notes: list[Note] = []
        for chunk in _chunked(note_ids, _NOTE_QUERY_CHUNK):
            for info in client.notes_info(chunk):
                notes.append(
                    Note(
                        id=info["noteId"],
                        model_name=info["modelName"],
                        tags=tuple(info["tags"]),
                        fields={name: value["value"] for name, value in info["fields"].items()},
                    )
                )
        card_ids = client.find_cards(f'deck:"{deck}"')
        cards: list[Card] = []
        for chunk in _chunked(card_ids, _CARD_QUERY_CHUNK):
            cards.extend(Card.from_info(info) for info in client.cards_info(chunk))

        reviews: list[Review] = []
        start = 0
        latest = client.latest_review_id(deck)
        while True:
            batch = client.card_reviews(deck, start_id=start)
            if not batch:
                break
            reviews.extend(Review.from_row(row) for row in batch)
            start = max(row.time for row in reviews)
            if start >= latest:
                break

        snapshots[deck] = DeckSnapshot(deck_name=deck, notes=notes, cards=cards, reviews=reviews)
    return snapshots


def save_snapshots(snapshots: dict[str, DeckSnapshot], path: Path) -> None:
    payload = {"decks": [snapshot.to_dict() for snapshot in snapshots.values()]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


def load_snapshots(path: Path) -> dict[str, DeckSnapshot]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {data["deck_name"]: DeckSnapshot.from_dict(data) for data in payload["decks"]}