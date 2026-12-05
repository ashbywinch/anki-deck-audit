"""Mining verification checks the cards and fields of an applied manifest."""

from __future__ import annotations

import json
from pathlib import Path

from pyfakefs.fake_filesystem import FakeFilesystem

from anki_deck_audit.commands.verify_mining import VerifyMining
from anki_deck_audit.mining_apply import MiningApply
from anki_deck_audit.remedy import Remedy


class FakeClient:
    def __init__(self) -> None:
        self.fields = {
            "Word": "куст",
            "Tag": "nm",
            "First Exs": "Куст растёт.",
            "First Tra": "The bush grows.",
            "Length 1": "13",
            "Length 2": "20",
            "Length 3": "20",
            "Length 4": "20",
        }

    def notes_info(self, ids: list[int]) -> list[dict]:
        return [{"noteId": ids[0], "fields": {name: {"value": value} for name, value in self.fields.items()}}]

    def find_cards(self, query: str) -> list[int]:
        return list(range(10))

    def cards_info(self, ids: list[int]) -> list[dict]:
        decks = {
            0: MiningApply.WORDS_DECK,
            1: MiningApply.SPEAKING_WORDS_DECK,
            2: Remedy.sentence_deck(20, listening=True),
            3: Remedy.sentence_deck(20, listening=False),
            4: Remedy.sentence_deck(20, listening=True),
            5: Remedy.sentence_deck(20, listening=False),
            6: Remedy.sentence_deck(20, listening=True),
            7: Remedy.sentence_deck(20, listening=False),
            8: Remedy.sentence_deck(20, listening=True),
            9: Remedy.sentence_deck(20, listening=False),
        }
        return [
            {"cardId": card_id, "ord": card_id, "deckName": decks[card_id], "queue": -1 if card_id in {2, 3} else 0}
            for card_id in ids
        ]

    def are_suspended(self, cards: list[int]) -> list[bool]:
        return [True for _ in cards]

    def model_templates(self, model: str) -> dict[str, dict[str, str]]:
        names = (
            "Listening",
            "Speaking",
            "Listening2",
            "Speaking2",
            "Listening3",
            "Speaking3",
            "Listening4",
            "Speaking4",
        )
        templates = {name: {"Front": "{{tts ru_RU:Text}}", "Back": ""} for name in names}
        templates["Speak Word"] = {"Front": "", "Back": "{{tts ru_RU:Word}}"}
        return templates


def test_verify_accepts_a_good_manifest(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps({"created": [{"note_id": 1, "word": "куст"}], "updated": [], "suspended": [2, 3]}),
        encoding="utf-8",
    )
    assert VerifyMining.verify(manifest, FakeClient()) == []
