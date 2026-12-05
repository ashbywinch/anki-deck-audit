#!/usr/bin/env python3
"""Verify a mining apply manifest against the live collection.

Checks the things a bad write would break: the new notes exist with their
fields, the word cards are in the word decks, the duplicate mined-sentence
cards are suspended, the contrast cards are in the length-graded decks, and
the templates use top-level TTS.  Exits non-zero with the failures.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.mining_apply import MiningApply
from anki_deck_audit.remedy import Remedy
from anki_deck_audit.shared.batch import Batch


@dataclass(frozen=True)
class VerifyMining:
    """The module's operations, one class."""

    lang: str = "ru"

    CHUNK = 100

    @staticmethod
    def _cards(client: AnkiConnect, note_id: int) -> list[Any]:
        return client.cards_info(client.find_cards(f"nid:{note_id}"))

    @staticmethod
    def _fail(failures: list[str], message: str) -> None:
        failures.append(message)

    @staticmethod
    def _field_values(info: Any) -> dict[str, str]:
        """The field values of one AnkiConnect note-info row."""
        return {name: value["value"] for name, value in info["fields"].items()}

    @staticmethod
    def _note_info(client: Any, note_id: int, failures: list[str], label: str) -> Any | None:
        """The one note-info row, or a recorded failure when Anki no longer has it."""
        info = client.notes_info([note_id])
        if not info:
            VerifyMining._fail(failures, f"{label}: note {note_id} missing")
            return None
        return info[0]

    @staticmethod
    def _deleted_ids(fixes_path: Path | None) -> set[int]:
        if not fixes_path or not fixes_path.exists():
            return set()
        fixes = json.loads(fixes_path.read_text(encoding="utf-8"))
        return {int(note) for item in fixes.get("deleted", []) for note in item["notes"]}

    @staticmethod
    def _verify_created(item: Any, client: Any, failures: list[str]) -> None:
        note_id = int(item["note_id"])
        info = VerifyMining._note_info(client, note_id, failures, item["word"])
        if info is None:
            return
        fields = VerifyMining._field_values(info)
        for name in ("Word", "Tag", "First Exs", "First Tra"):
            if not fields.get(name, "").strip():
                VerifyMining._fail(failures, f"{item['word']}: field {name} empty")
        by_ord = {int(card["ord"]): card for card in VerifyMining._cards(client, note_id)}
        VerifyMining._verify_card_decks(by_ord, fields, item["word"], failures)

    @staticmethod
    def _verify_card_decks(
        by_ord: dict[int, Any],
        fields: dict[str, str],
        word: str,
        failures: list[str],
    ) -> None:
        for ordinal, deck in ((0, MiningApply.WORDS_DECK), (1, MiningApply.SPEAKING_WORDS_DECK)):
            if by_ord.get(ordinal, {}).get("deckName") != deck:
                VerifyMining._fail(failures, f"{word}: ord {ordinal} in {by_ord.get(ordinal, {}).get('deckName')}")
        for ordinal in (2, 3):
            card = by_ord.get(ordinal)
            if card is None or int(card["queue"]) != -1:
                VerifyMining._fail(failures, f"{word}: duplicate ord {ordinal} not suspended")
        for ords, listening in ((MiningApply.LISTENING_ORDS, True), (MiningApply.SPEAKING_ORDS, False)):
            for ordinal, slot in ords.items():
                card = by_ord.get(ordinal)
                if card is None:
                    continue
                length = int(fields.get(f"Length {slot}", "0") or 0)
                expected = Remedy.sentence_deck(length, listening=listening)
                if card["deckName"] != expected:
                    VerifyMining._fail(failures, f"{word}: ord {ordinal} in {card['deckName']} != {expected}")

    @staticmethod
    def _verify_updated(item: Any, client: Any, failures: list[str]) -> None:
        note_id = int(item["note_id"])
        info = VerifyMining._note_info(client, note_id, failures, f"updated {item['lemma']}")
        if info is None:
            return
        fields = VerifyMining._field_values(info)
        for name in item["fields"]:
            if fields.get(name, "") != item["fields"][name]:
                VerifyMining._fail(failures, f"{item['lemma']}: field {name} not applied")

    @staticmethod
    def _verify_suspended(manifest: Any, client: Any, failures: list[str]) -> None:
        for chunk in Batch.chunks(manifest.get("suspended", []), VerifyMining.CHUNK):
            states = client.are_suspended(chunk)
            not_suspended = sum(1 for state in states if state is False)
            if not_suspended:
                VerifyMining._fail(failures, f"{not_suspended} manifest cards not suspended")

    @staticmethod
    def _verify_templates(client: Any, failures: list[str]) -> None:
        templates = client.model_templates("Russian Vocabulary")
        for name in (
            "Listening",
            "Speaking",
            "Listening2",
            "Speaking2",
            "Listening3",
            "Speaking3",
            "Listening4",
            "Speaking4",
        ):
            template = templates.get(name, {})
            if "{{tts ru_RU:" not in template.get("Front", "") + template.get("Back", ""):
                VerifyMining._fail(failures, f"template {name} has no top-level TTS")
            if "{{#" in template.get("Front", "") and "{{tts" in template.get("Front", ""):
                VerifyMining._fail(failures, f"template {name} wraps TTS in a conditional")
        if "{{tts ru_RU:Word}}" not in templates.get("Speak Word", {}).get("Back", ""):
            VerifyMining._fail(failures, "Speak Word has no top-level word TTS")

    @staticmethod
    def verify(manifest_path: Path, client: Any, fixes_path: Path | None = None) -> list[str]:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        failures: list[str] = []
        deleted_ids = VerifyMining._deleted_ids(fixes_path)
        created = [item for item in manifest.get("created", []) if int(item["note_id"]) not in deleted_ids]
        updated = manifest.get("updated", [])

        for item in created:
            VerifyMining._verify_created(item, client, failures)
        for item in updated:
            VerifyMining._verify_updated(item, client, failures)
        VerifyMining._verify_suspended(manifest, client, failures)
        VerifyMining._verify_templates(client, failures)

        print(
            f"verified {len(created)} created, {len(updated)} updated, "
            f"{len(manifest.get('suspended', []))} suspended cards, {len(failures)} failures"
        )
        return failures
