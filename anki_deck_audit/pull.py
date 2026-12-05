"""Deck snapshots: notes, cards, and review logs pulled from Anki.

A snapshot is the single input to every analysis: fetched once, cached as
JSON under ``data/``, reused across runs with ``--no-refresh``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypedDict

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.shared.batch import Batch


class Pull:
    """The read side of AnkiConnect: snapshots and their JSON cache."""

    BUTTON_AGAIN = 1
    NOTE_QUERY_CHUNK = 100
    CARD_QUERY_CHUNK = 200

    class NoteRecord(TypedDict):
        id: int
        model_name: str
        tags: list[str]
        fields: dict[str, str]

    class CardRecord(TypedDict):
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
        ord: int

    class ReviewRecord(TypedDict):
        time: int
        card_id: int
        button: int
        new_interval: int
        prev_interval: int
        duration: int
        review_type: int

    class DeckRecord(TypedDict):
        deck_name: str
        notes: list[Any]
        cards: list[Any]
        reviews: list[Any]

    class CacheRecord(TypedDict):
        decks: list[Any]

    @dataclass(frozen=True)
    class Note:
        id: int
        model_name: str
        tags: tuple[str, ...]
        fields: dict[str, str]

        def text(self, name: str) -> str:
            return self.fields.get(name, "")

        def record(self) -> Pull.NoteRecord:
            return Pull.NoteRecord(
                id=self.id,
                model_name=self.model_name,
                tags=list(self.tags),
                fields=self.fields,
            )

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
        # Card-template ordinal: 0/1 are the word cards, 2+ the sentence cards.
        # Defaulted so caches written before the field existed still load.
        ord: int = 0

        @classmethod
        def from_info(cls, info: Any) -> Pull.Card:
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
                ord=info["ord"],
            )

        def record(self) -> Pull.CardRecord:
            return Pull.CardRecord(
                id=self.id,
                note_id=self.note_id,
                model_name=self.model_name,
                deck_name=self.deck_name,
                queue=self.queue,
                card_type=self.card_type,
                reps=self.reps,
                lapses=self.lapses,
                interval=self.interval,
                due=self.due,
                left=self.left,
                ord=self.ord,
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
        def from_row(cls, row: Any) -> Pull.Review:
            return cls(
                time=int(row[0]),
                card_id=int(row[1]),
                button=int(row[3]),
                new_interval=int(row[4]),
                prev_interval=int(row[5]),
                duration=int(row[7]),
                review_type=int(row[8]),
            )

        @classmethod
        def from_mapping(cls, card_id: int, row: Any) -> Pull.Review:
            """One row from AnkiConnect's ``getReviewsOfCards`` (keyed by card)."""
            return cls(
                time=int(row["id"]),
                card_id=card_id,
                button=int(row["ease"]),
                new_interval=int(row["ivl"]),
                prev_interval=int(row["lastIvl"]),
                duration=int(row["time"]),
                review_type=int(row["type"]),
            )

        def record(self) -> Pull.ReviewRecord:
            return Pull.ReviewRecord(
                time=self.time,
                card_id=self.card_id,
                button=self.button,
                new_interval=self.new_interval,
                prev_interval=self.prev_interval,
                duration=self.duration,
                review_type=self.review_type,
            )

    class Snapshots(dict[str, "DeckSnapshot"]):
        """The deck-name -> snapshot cache."""

    @dataclass
    class DeckSnapshot:
        """Everything pulled for one leaf deck."""

        deck_name: str
        notes: list[Any] = field(default_factory=list)
        cards: list[Any] = field(default_factory=list)
        reviews: list[Any] = field(default_factory=list)
        note_index: dict[int, Any] = field(default_factory=dict)
        card_index: dict[int, Any] = field(default_factory=dict)

        def __post_init__(self) -> None:
            self.note_index = {note.id: note for note in self.notes}
            self.card_index = {card.id: card for card in self.cards}

        def cards_for_note(self, note_id: int) -> list[Any]:
            return [card for card in self.cards if card.note_id == note_id]

        def reviews_for_card(self, card_id: int) -> list[Any]:
            return [review for review in self.reviews if review.card_id == card_id]

        def reviewed_card_count(self) -> int:
            reviewed = {review.card_id for review in self.reviews}
            return len(reviewed)

        def to_dict(self) -> Pull.DeckRecord:
            return Pull.DeckRecord(
                deck_name=self.deck_name,
                notes=[note.record() for note in self.notes],
                cards=[card.record() for card in self.cards],
                reviews=[review.record() for review in self.reviews],
            )

        @classmethod
        def from_dict(cls, data: Any) -> Pull.DeckSnapshot:
            return cls(
                deck_name=data["deck_name"],
                notes=[
                    Pull.Note(
                        id=n["id"],
                        model_name=n["model_name"],
                        tags=tuple(n["tags"]),
                        fields=n["fields"],
                    )
                    for n in data["notes"]
                ],
                cards=[
                    Pull.Card(
                        id=c["id"],
                        note_id=c["note_id"],
                        model_name=c["model_name"],
                        deck_name=c["deck_name"],
                        queue=c["queue"],
                        card_type=c["card_type"],
                        reps=c["reps"],
                        lapses=c["lapses"],
                        interval=c["interval"],
                        due=c["due"],
                        left=c["left"],
                        ord=c.get("ord", 0),
                    )
                    for c in data["cards"]
                ],
                reviews=[
                    Pull.Review(**{key: row[key] for key in Pull.Review.__dataclass_fields__})
                    for row in data["reviews"]
                ],
            )

    def __init__(self, client: AnkiConnect) -> None:
        self.client: AnkiConnect = client

    @staticmethod
    def leaf_decks(deck_names: list[str]) -> list[str]:
        """Decks that are not the parent of another deck (no ``::`` descendants)."""
        names = set(deck_names)
        return sorted(
            deck for deck in names if not any(deck != other and other.startswith(f"{deck}::") for other in names)
        )

    @classmethod
    def expand_roots(cls, deck_names: list[str], roots: list[str]) -> list[str]:
        """Leaf decks whose name equals a root or starts with ``root + "::"``."""
        matching = [deck for deck in deck_names if any(deck == root or deck.startswith(f"{root}::") for root in roots)]
        return cls.leaf_decks(matching)

    @staticmethod
    def _note_from_info(info: Any) -> Pull.Note:
        return Pull.Note(
            id=info["noteId"],
            model_name=info["modelName"],
            tags=tuple(info["tags"]),
            fields={name: value["value"] for name, value in info["fields"].items()},
        )

    def deck(self, deck: str) -> Pull.DeckSnapshot:
        """Notes and cards for one deck, without the review log.

        Candidate classification needs card state (interval, reps, lapses,
        queue) and example fields, never the review history.  Skipping the
        review pull makes a 5,000-note vocabulary deck cheap to inspect.
        """
        note_ids = self.client.find_notes(f'deck:"{deck}"')
        notes: list[Pull.Note] = []
        for chunk in Batch.chunks(note_ids, self.NOTE_QUERY_CHUNK):
            notes.extend(self._note_from_info(info) for info in self.client.notes_info(chunk))
        card_ids = self.client.find_cards(f'deck:"{deck}"')
        cards: list[Pull.Card] = []
        for chunk in Batch.chunks(card_ids, self.CARD_QUERY_CHUNK):
            cards.extend(Pull.Card.from_info(info) for info in self.client.cards_info(chunk))
        return Pull.DeckSnapshot(deck_name=deck, notes=notes, cards=cards)

    def decks(self, decks: list[str]) -> Pull.Snapshots:
        """Pull notes, cards, and the full review log for each leaf deck."""
        snapshots = Pull.Snapshots()
        for deck in decks:
            note_ids = self.client.find_notes(f'deck:"{deck}"')
            notes: list[Pull.Note] = []
            for chunk in Batch.chunks(note_ids, self.NOTE_QUERY_CHUNK):
                notes.extend(self._note_from_info(info) for info in self.client.notes_info(chunk))
            card_ids = self.client.find_cards(f'deck:"{deck}"')
            cards: list[Pull.Card] = []
            for chunk in Batch.chunks(card_ids, self.CARD_QUERY_CHUNK):
                cards.extend(Pull.Card.from_info(info) for info in self.client.cards_info(chunk))

            reviews: list[Pull.Review] = []
            start = 0
            latest = self.client.latest_review_id(deck)
            while True:
                batch = self.client.card_reviews(deck, start_id=start)
                if not batch:
                    break
                reviews.extend(Pull.Review.from_row(row) for row in batch)
                start = max(row.time for row in reviews)
                if start >= latest:
                    break

            snapshots[deck] = Pull.DeckSnapshot(deck_name=deck, notes=notes, cards=cards, reviews=reviews)
        return snapshots

    def note_family(self, note_ids: list[int], label: str) -> Pull.DeckSnapshot:
        """One snapshot of the notes and *every* card they own, across decks.

        A Russian Vocabulary note fans out into word cards and sentence cards
        that live in different decks. ``decks`` only sees the cards of the
        deck being pulled; this collects the whole family, with the review log
        fetched per card (AnkiConnect's ``getReviewsOfCards``).
        """
        ordered = sorted(set(note_ids))
        if not ordered:
            return Pull.DeckSnapshot(deck_name=label)
        notes: list[Pull.Note] = []
        cards: list[Pull.Card] = []
        reviews: list[Pull.Review] = []
        for chunk in Batch.chunks(ordered, self.NOTE_QUERY_CHUNK):
            notes.extend(self._note_from_info(info) for info in self.client.notes_info(chunk))
            query = " or ".join(f"nid:{note_id}" for note_id in chunk)
            for card_chunk in Batch.chunks(self.client.find_cards(query), self.CARD_QUERY_CHUNK):
                cards.extend(Pull.Card.from_info(info) for info in self.client.cards_info(card_chunk))
        card_ids = [card.id for card in cards]
        for chunk in Batch.chunks(card_ids, self.CARD_QUERY_CHUNK):
            for card_id, rows in self.client.reviews_of_cards(chunk).items():
                reviews.extend(Pull.Review.from_mapping(card_id, row) for row in rows)
        return Pull.DeckSnapshot(deck_name=label, notes=notes, cards=cards, reviews=reviews)

    @staticmethod
    def save(snapshots: Pull.Snapshots, path: Path) -> None:
        payload = Pull.CacheRecord(decks=[snapshot.to_dict() for snapshot in snapshots.values()])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")

    @staticmethod
    def load(path: Path) -> Pull.Snapshots:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return Pull.Snapshots({data["deck_name"]: Pull.DeckSnapshot.from_dict(data) for data in payload["decks"]})
