"""Import-proposal orchestration tests — DI fake client, no live Anki."""

from __future__ import annotations

from pathlib import Path
from typing import override

import pytest
from pyfakefs.fake_filesystem import FakeFilesystem

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.deck_changes import DeckChanges
from anki_deck_audit.importing import (
    ImportResult,
    import_planned,
    missing_decks,
    plan_notes,
)
from anki_deck_audit.proposal import Proposal, ProposalCard


def proposal(deck: str, *cards: tuple[str, str]) -> Proposal:
    return Proposal(
        deck=deck,
        gap="test",
        cards=[ProposalCard(front=front, back=back) for front, back in cards],
    )


class FakeClient(AnkiConnect):
    """In-memory AnkiConnect stand-in: logs calls, simulates note ids."""

    def __init__(self, decks: list[str]) -> None:
        super().__init__("http://fake.invalid")
        self._decks = decks
        self._next_id = 100
        self.calls: list[str] = []
        self.exported: list[str] = []

    @override
    def deck_names(self) -> list[str]:
        return list(self._decks)

    @override
    def invoke(self, action: str, **params: object) -> object:
        self.calls.append(action)
        if action == "exportPackage":
            self.exported.append(str(params["path"]))
            return True
        if action == "canAddNotes":
            notes = params["notes"]
            assert isinstance(notes, list)
            return [True] * len(notes)
        if action == "addNotes":
            notes = params["notes"]
            assert isinstance(notes, list)
            return [self._next_id + i for i in range(len(notes))]
        raise AssertionError(f"unexpected action {action}")


def test_plan_notes_flattens_proposals() -> None:
    proposals = [
        proposal("D1", ("A", "А"), ("B", "Б")),
        proposal("D2", ("C", "В")),
    ]
    planned = plan_notes(proposals)
    assert [(note.deck, note.front, note.back) for note in planned] == [
        ("D1", "A", "А"),
        ("D1", "B", "Б"),
        ("D2", "C", "В"),
    ]
    payload = planned[0].to_payload().to_dict()
    assert payload["deckName"] == "D1"
    assert payload["modelName"] == "Basic"
    assert payload["fields"] == {"Front": "A", "Back": "А"}


def test_missing_decks_reports_absent_names() -> None:
    client = FakeClient(["D1"])
    proposals = [proposal("D1", ("A", "А")), proposal("D2", ("B", "Б"))]
    assert missing_decks(client, proposals) == ["D2"]


def test_import_planned_gates_then_adds() -> None:
    client = FakeClient(["D1", "D2"])
    planned = plan_notes([proposal("D1", ("A", "А")), proposal("D2", ("B", "Б"), ("C", "В"))])
    results = import_planned(client, planned)
    assert client.calls == ["canAddNotes", "addNotes"]
    assert results == [
        ImportResult(deck="D1", added=1, first_ids=[100]),
        ImportResult(deck="D2", added=2, first_ids=[101, 102]),
    ]


def test_import_planned_fails_when_blocked() -> None:
    class BlockingClient(FakeClient):
        @override
        def invoke(self, action: str, **params: object) -> object:
            if action == "canAddNotes":
                return [True, False]
            return super().invoke(action, **params)

    client = BlockingClient(["D1"])
    planned = plan_notes([proposal("D1", ("A", "А"), ("B", "Б"))])
    with pytest.raises(DeckChanges.Error, match="blocked"):
        import_planned(client, planned)


def test_backup_exports_apkg(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    client = FakeClient(["A::B", "C"])
    exported = DeckChanges(client).backup(["A::B", "C"], tmp_path)
    assert len(exported) == 2
    assert client.exported == [str(path) for path in exported]
    assert exported[0].name == "A__B.apkg"
