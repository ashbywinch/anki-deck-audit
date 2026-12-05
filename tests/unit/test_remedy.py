"""Remedy orchestration — a fake collection that generates cards like Anki."""

from __future__ import annotations

from pathlib import Path
from typing import Any, override

import pytest
from conftest import allow_morphology
from pyfakefs.fake_filesystem import FakeFilesystem

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.remedy import Remedy
from anki_deck_audit.sentences import Sentences

WORD_DECK = "_Русский Язык::Аудирование (Слова)"
SLOT_ORDS = {"Second Exs": (4, 5), "Third Exs": (6, 7), "Fourth Exs": (8, 9)}


def note_fields() -> dict[str, str]:
    return {
        "Word": "вода́",
        "Tag": "nf",
        "Meaning": "water",
        "First Exs": "Выпей воды.",
        "First Tra": "Drink some water.",
        "Second Exs": "",
        "Second Tra": "",
        "Third Exs": "",
        "Third Tra": "",
        "Fourth Exs": "",
        "Fourth Tra": "",
        "Length 2": "0",
        "Length 3": "0",
        "Length 4": "0",
    }


def water_set() -> Sentences.SentenceSet:
    return Sentences.SentenceSet(
        note_id=1,
        word="вода́",
        sentences=(
            Sentences.Sentence(slot=2, ru="Холодная вода стоит в кувшине.", en="Cold water stands in the jug."),
            Sentences.Sentence(slot=3, ru="Я выпил стакан воды.", en="I drank a glass of water."),
            Sentences.Sentence(slot=4, ru="В воде плавают рыбы.", en="Fish swim in the water."),
        ),
    )


class _FakeTransport(AnkiConnect.Transport):
    def __init__(self, owner: Any) -> None:
        super().__init__("http://fake.invalid")
        self.owner = owner

    @override
    def send(self, request: AnkiConnect.Request) -> Any:
        return self.owner.handle(request["action"], **request["params"])


class FakeCollection(AnkiConnect):
    def __init__(self) -> None:
        super().__init__("http://fake.invalid")
        self.transport = _FakeTransport(self)
        self.notes = {1: note_fields()}
        self.cards: dict[int, dict[str, Any]] = {
            10: {"cardId": 10, "note": 1, "ord": 0, "deckName": WORD_DECK, "queue": 2},
            11: {"cardId": 11, "note": 1, "ord": 1, "deckName": "_Русский Язык::Говорение::0. Words", "queue": 2},
        }
        self.templates: dict[str, dict[str, str]] = {
            name: {"Front": "", "Back": ""}
            for name in ("Read Word", "Speak Word", "Listening", "Speaking", "Listening2", "Speaking2")
        }
        self.suspended: set[int] = set()
        self.next_card = 100
        self.calls: list[str] = []

    def handle(self, action: str, **params: Any) -> Any:
        self.calls.append(action)
        if action == "notesInfo":
            return [
                {"noteId": note_id, "fields": {name: {"value": value} for name, value in self.notes[note_id].items()}}
                for note_id in params["notes"]
            ]
        if action == "findCards":
            query = str(params["query"])
            if query.startswith('deck:"'):
                return []
            note_ids = {int(part.split(":")[1]) for part in query.split(" or ")}
            return [card_id for card_id, card in self.cards.items() if card["note"] in note_ids]
        if action == "cardsInfo":
            return [dict(self.cards[card_id]) for card_id in params["cards"]]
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
        if action == "updateNoteFields":
            note = params["note"]
            self.notes[int(note["id"])].update(note["fields"])
            for field, ords in SLOT_ORDS.items():
                if field not in note["fields"]:
                    continue
                for ordinal in ords:
                    if not any(card["note"] == note["id"] and card["ord"] == ordinal for card in self.cards.values()):
                        self.cards[self.next_card] = {
                            "cardId": self.next_card,
                            "note": int(note["id"]),
                            "ord": ordinal,
                            "deckName": WORD_DECK,
                            "queue": 0,
                        }
                        self.next_card += 1
            return None
        if action == "areSuspended":
            return [card in self.suspended for card in params["cards"]]
        if action == "suspend":
            self.suspended.update(params["cards"])
            return True
        if action == "changeDeck":
            for card_id in params["cards"]:
                self.cards[card_id]["deckName"] = params["deck"]
            return None
        if action == "exportPackage":
            return True
        if action == "deckNames":
            return [WORD_DECK, Remedy.LISTENING_DECK, Remedy.SPEAKING_DECK]
        if action == "createDeck":
            return 1
        raise AssertionError(f"unexpected action {action}")

    @override
    def invoke(self, action: str, **params: Any) -> Any:
        return self.handle(action, **params)


def test_dry_run_writes_nothing(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    allow_morphology(fs)
    client = FakeCollection()
    report = Remedy.apply_sentence_sets(
        client,
        [water_set()],
        Remedy.RemedyApplyOptions(
            dry_run=True,
            suspend_words=True,
            backup_dir=tmp_path / "backups",
            manifest_path=tmp_path / "manifest.json",
        ),
    )
    assert report.fields_changed == 9
    assert report.cards_created == 6
    assert report.word_cards_suspended == 1
    assert set(report.templates_written) == {"Listening3", "Speaking3", "Listening4", "Speaking4"}
    assert "updateNoteFields" not in client.calls
    assert not (tmp_path / "manifest.json").exists()


def test_apply_writes_fields_moves_cards_and_suspends_the_word(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    allow_morphology(fs)
    client = FakeCollection()
    manifest = tmp_path / "manifest.json"
    report = Remedy.apply_sentence_sets(
        client,
        [water_set()],
        Remedy.RemedyApplyOptions(
            dry_run=False,
            suspend_words=True,
            backup_dir=tmp_path / "backups",
            manifest_path=manifest,
        ),
    )
    assert report.cards_created == 6
    assert report.cards_moved == {Remedy.LISTENING_DECK: 3, Remedy.SPEAKING_DECK: 3}
    assert client.notes[1]["Third Exs"] == "Я выпил стакан воды."
    assert client.notes[1]["Length 4"] == str(len("В воде плавают рыбы."))
    moved = {card["ord"]: card["deckName"] for card in client.cards.values() if card["ord"] >= 4}
    assert moved == {
        4: Remedy.LISTENING_DECK,
        5: Remedy.SPEAKING_DECK,
        6: Remedy.LISTENING_DECK,
        7: Remedy.SPEAKING_DECK,
        8: Remedy.LISTENING_DECK,
        9: Remedy.SPEAKING_DECK,
    }
    assert client.suspended == {10}
    assert manifest.exists()


def test_gate_stops_the_batch_before_any_write(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    allow_morphology(fs)
    client = FakeCollection()
    bad = Sentences.SentenceSet(
        note_id=1,
        word="вода́",
        sentences=(Sentences.Sentence(slot=2, ru="Холодная жидкость стоит здесь.", en="Cold liquid stands here."),),
    )
    with pytest.raises(Remedy.RemedyBlockedError):
        Remedy.apply_sentence_sets(
            client,
            [bad],
            Remedy.RemedyApplyOptions(
                dry_run=False,
                suspend_words=True,
                backup_dir=tmp_path / "backups",
                manifest_path=tmp_path / "manifest.json",
            ),
        )
    assert "updateNoteFields" not in client.calls
    assert not (tmp_path / "manifest.json").exists()
