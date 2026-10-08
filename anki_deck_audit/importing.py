"""Import proposed cards into Anki via AnkiConnect.

One ``Basic`` card per proposal (English front, Russian back), no tags,
no annotations. The flow: resolve deck names, export .apkg backups,
gate on ``canAddNotes``, ``addNotes``, and return what was added.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.proposal import Proposal

MODEL_NAME = "Basic"


@dataclass(frozen=True)
class PlannedNote:
    deck: str
    front: str
    back: str

    def to_payload(self) -> dict[str, object]:
        return {
            "deckName": self.deck,
            "modelName": MODEL_NAME,
            "fields": {"Front": self.front, "Back": self.back},
            "options": {"allowDuplicate": True},
        }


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


def backup_decks(client: AnkiConnect, decks: list[str], out_dir: Path) -> list[Path]:
    """Export each deck as .apkg (scheduling included) before mutating.

    AnkiConnect resolves export paths against Anki's collection.media
    folder, not the client — pass absolute paths or the file lands on the
    server side.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    exported: list[Path] = []
    for deck in decks:
        safe_name = deck.replace("::", "__")
        path = (out_dir / f"{safe_name}.apkg").resolve()
        client.invoke("exportPackage", deck=deck, path=str(path), includeSched=True)
        exported.append(path)
    return exported
def import_planned(client: AnkiConnect, planned: list[PlannedNote]) -> list[ImportResult]:
    """Gate with canAddNotes, then add; group results by deck."""
    payloads = [note.to_payload() for note in planned]
    allowed = client.invoke("canAddNotes", notes=payloads)
    if not all(allowed):
        blocked = [planned[i].front for i, ok in enumerate(allowed) if not ok][:5]
        raise RuntimeError(f"canAddNotes blocked {sum(1 for ok in allowed if not ok)} notes, e.g. {blocked}")
    created = client.invoke("addNotes", notes=payloads)
    by_deck: dict[str, list[int]] = {}
    for note, note_id in zip(planned, created, strict=True):
        by_deck.setdefault(note.deck, []).append(int(note_id))
    return [ImportResult(deck=deck, added=len(ids), first_ids=ids[:3]) for deck, ids in sorted(by_deck.items())]