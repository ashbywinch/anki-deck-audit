"""Mutation-path tests — a fake AnkiConnect records every write verb."""

from __future__ import annotations

from pathlib import Path
from typing import Any, override

import pytest
from pyfakefs.fake_filesystem import FakeFilesystem

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.deck_changes import DeckChanges


class _FakeTransport(AnkiConnect.Transport):
    def __init__(self, owner: FakeAnki) -> None:
        super().__init__("http://fake.invalid")
        self.owner = owner

    @override
    def send(self, request: AnkiConnect.Request) -> Any:
        return self.owner.handle(request["action"], **request["params"])


class FakeAnki(AnkiConnect):
    def __init__(self, decks: list[str] | None = None) -> None:
        super().__init__("http://fake.invalid")
        self.transport = _FakeTransport(self)
        self.decks = list(decks or [])
        self.templates: dict[str, dict[str, str]] = {}
        self.suspended_cards: set[int] = set()
        self.moved: list[tuple[list[int], str]] = []
        self.created_decks: list[str] = []
        self.exported: list[str] = []
        self.deleted: list[int] = []
        self.calls: list[str] = []
        self.blocked = False
        self.null_ids = False

    def handle(self, action: str, **params: Any) -> Any:
        self.calls.append(action)
        if action == "canAddNotes":
            notes = params["notes"]
            return [not self.blocked for _ in notes]
        if action == "addNotes":
            notes = params["notes"]
            return [None if self.null_ids else 100 + i for i in range(len(notes))]
        if action == "exportPackage":
            self.exported.append(str(params["path"]))
            return True
        if action == "deckNames":
            return list(self.decks)
        if action == "createDeck":
            self.created_decks.append(str(params["deck"]))
            self.decks.append(str(params["deck"]))
            return 1
        if action == "modelTemplates":
            return self.templates
        if action == "modelTemplateAdd":
            template = params["template"]
            self.templates[str(template["Name"])] = {
                "Front": str(template["Front"]),
                "Back": str(template["Back"]),
            }
            return None
        if action == "updateModelTemplates":
            model = params["model"]
            for name, template in model["templates"].items():
                self.templates[str(name)] = {
                    "Front": str(template["Front"]),
                    "Back": str(template["Back"]),
                }
            return None
        if action == "areSuspended":
            return [card in self.suspended_cards for card in params["cards"]]
        if action == "suspend":
            self.suspended_cards.update(params["cards"])
            return True
        if action == "unsuspend":
            self.suspended_cards.difference_update(params["cards"])
            return True
        if action == "setSpecificValueOfCard":
            card = int(params["card"])
            if params["keys"] == ["queue"] and int(params["newValues"][0]) == 0:
                self.suspended_cards.discard(card)
            return [True]
        if action == "changeDeck":
            self.moved.append((list(params["cards"]), str(params["deck"])))
            return None
        if action == "deleteNotes":
            self.deleted.extend(int(note) for note in params["notes"])
            return None
        raise AssertionError(f"unexpected action {action}")

    @override
    def invoke(self, action: str, **params: Any) -> Any:
        return self.handle(action, **params)


def payload(front: str) -> DeckChanges.NotePayload:
    return DeckChanges.NotePayload(deck="D", model="Basic", fields={"Front": front, "Back": "B"})


def test_add_notes_gates_then_adds() -> None:
    client = FakeAnki()
    ids = DeckChanges(client).add_notes([payload("A"), payload("B")])
    assert ids == [100, 101]
    assert client.calls == ["canAddNotes", "addNotes"]


def test_add_notes_stops_before_writing_when_blocked() -> None:
    client = FakeAnki()
    client.blocked = True
    with pytest.raises(DeckChanges.Error, match="blocked"):
        DeckChanges(client).add_notes([payload("A")])
    assert "addNotes" not in client.calls


def test_add_notes_rejects_null_ids() -> None:
    client = FakeAnki()
    client.null_ids = True
    with pytest.raises(DeckChanges.Error, match="no id"):
        DeckChanges(client).add_notes([payload("A")])


def test_add_template_is_idempotent() -> None:
    client = FakeAnki()
    changes = DeckChanges(client)
    template = DeckChanges.CardTemplate(name="Listening3", front="F", back="B")
    assert changes.add_template("Russian Vocabulary", template)
    assert not changes.add_template("Russian Vocabulary", template)
    assert client.calls.count("modelTemplateAdd") == 1


def test_add_template_updates_when_content_differs() -> None:
    client = FakeAnki()
    client.templates["Listening3"] = {"Front": "old", "Back": "old"}
    changes = DeckChanges(client)
    assert changes.add_template("Russian Vocabulary", DeckChanges.CardTemplate(name="Listening3", front="F", back="B"))
    assert client.templates["Listening3"] == {"Front": "F", "Back": "B"}
    assert client.calls[-1] == "updateModelTemplates"


def test_suspend_only_changes_active_cards() -> None:
    client = FakeAnki()
    client.suspended_cards.add(2)
    count = DeckChanges(client).suspend_cards([1, 2, 3])
    assert count == 2
    assert client.suspended_cards == {1, 2, 3}
    assert client.calls.count("suspend") == 1


def test_unsuspend_only_changes_suspended_cards() -> None:
    client = FakeAnki()
    client.suspended_cards.update({1, 2})
    count = DeckChanges(client).unsuspend_cards([1, 2, 3])
    assert count == 2
    assert client.suspended_cards == set()
    assert client.calls.count("unsuspend") == 1


def test_release_new_cards_sets_the_queue_without_an_unsuspend_reset() -> None:
    client = FakeAnki()
    client.suspended_cards.update({1, 2})
    released = DeckChanges(client).release_new_cards([1, 2])
    assert released == 2
    assert client.suspended_cards == set()
    assert client.calls.count("setSpecificValueOfCard") == 2
    assert "unsuspend" not in client.calls


def test_move_cards_is_a_no_op_for_an_empty_list() -> None:
    client = FakeAnki()
    DeckChanges(client).move_cards([], "D2")
    assert client.moved == []


def test_ensure_decks_creates_only_missing_names() -> None:
    client = FakeAnki(decks=["A"])
    created = DeckChanges(client).ensure_decks(["A", "B", "C"])
    assert created == ["B", "C"]
    assert client.created_decks == ["B", "C"]


def test_delete_notes_goes_through_the_mutation_path() -> None:
    client = FakeAnki()
    assert DeckChanges(client).delete_notes([1, 2]) == 2
    assert client.deleted == [1, 2]


def test_backup_exports_absolute_paths(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    client = FakeAnki()
    exported = DeckChanges(client).backup(["A::B"], tmp_path)
    assert exported == [(tmp_path / "A__B.apkg").resolve()]
    assert client.exported == [str(exported[0])]
