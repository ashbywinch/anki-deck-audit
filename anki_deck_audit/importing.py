"""Import proposed cards into Anki via AnkiConnect.

One ``Basic`` card per proposal (English front, Russian back), no tags, no
annotations. This module owns the proposal→plan mapping; the mutations
themselves live in :mod:`anki_deck_audit.deck_changes`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypedDict

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.deck_changes import DeckChanges
from anki_deck_audit.shared.proposal import Proposal


class Importing:
    """The proposal → planned-note → written-note path."""

    MODEL_NAME = "Basic"

    @dataclass(frozen=True)
    class PlannedNote:
        deck: str
        front: str
        back: str

        class Fields(TypedDict):
            """The Basic model's field values."""

            Front: str
            Back: str

        def to_payload(self) -> DeckChanges.NotePayload:
            return DeckChanges.NotePayload(
                deck=self.deck,
                model=Importing.MODEL_NAME,
                fields=Importing.PlannedNote.Fields(Front=self.front, Back=self.back),
            )

    class Plans(list["Importing.PlannedNote"]):
        """The flattened planned notes."""

    @dataclass(frozen=True)
    class Result:
        deck: str
        added: int
        first_ids: list[int]

    class Results(list["Importing.Result"]):
        """The per-deck import results."""

    @classmethod
    def plan(cls, proposals: list[Proposal]) -> Plans:
        """Flatten proposals into one planned card per proposal card."""
        return cls.Plans(
            cls.PlannedNote(deck=proposal.deck, front=card.front, back=card.back)
            for proposal in proposals
            for card in proposal.cards
        )

    @staticmethod
    def missing(client: AnkiConnect, proposals: list[Proposal]) -> list[str]:
        """Proposal deck names that don't exist in Anki (or a subdeck of a known root)."""
        known = set(client.deck_names())
        return sorted({proposal.deck for proposal in proposals if proposal.deck not in known})

    @staticmethod
    def run(client: AnkiConnect, planned: Plans) -> Results:
        """Gate with canAddNotes, then add; group results by deck."""
        created = DeckChanges(client).add_notes([note.to_payload() for note in planned])
        by_deck: dict[str, list[int]] = {}
        for note, note_id in zip(planned, created, strict=True):
            by_deck.setdefault(note.deck, []).append(note_id)
        return Importing.Results(
            Importing.Result(deck=deck, added=len(ids), first_ids=ids[:3]) for deck, ids in sorted(by_deck.items())
        )
