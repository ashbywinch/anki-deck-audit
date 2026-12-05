"""Import proposed cards into Anki via AnkiConnect.

One ``Basic`` card per proposal (English front, Russian back), no tags, no
annotations. This module owns the proposal→plan mapping; the mutations
themselves live in :mod:`anki_deck_audit.deck_changes`.
"""

from __future__ import annotations

from dataclasses import dataclass

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.deck_changes import DeckChanges
from anki_deck_audit.proposal import Proposal

MODEL_NAME = "Basic"


@dataclass(frozen=True)
class PlannedNote:
    deck: str
    front: str
    back: str

    def to_payload(self) -> DeckChanges.NotePayload:
        return DeckChanges.NotePayload(
            deck=self.deck,
            model=MODEL_NAME,
            fields={"Front": self.front, "Back": self.back},
        )


@dataclass(frozen=True)
class ImportResult:
    deck: str
    added: int
    first_ids: list[int]


def plan_notes(proposals: list[Proposal]) -> list[PlannedNote]:
    """Flatten proposals into one planned card per proposal card."""
    return [
        PlannedNote(deck=proposal.deck, front=card.front, back=card.back)
        for proposal in proposals
        for card in proposal.cards
    ]


def missing_decks(client: AnkiConnect, proposals: list[Proposal]) -> list[str]:
    """Proposal deck names that don't exist in Anki (or a subdeck of a known root)."""
    known = set(client.deck_names())
    return sorted({proposal.deck for proposal in proposals if proposal.deck not in known})


def import_planned(client: AnkiConnect, planned: list[PlannedNote]) -> list[ImportResult]:
    """Gate with canAddNotes, then add; group results by deck."""
    created = DeckChanges(client).add_notes([note.to_payload() for note in planned])
    by_deck: dict[str, list[int]] = {}
    for note, note_id in zip(planned, created, strict=True):
        by_deck.setdefault(note.deck, []).append(note_id)
    return [ImportResult(deck=deck, added=len(ids), first_ids=ids[:3]) for deck, ids in sorted(by_deck.items())]
