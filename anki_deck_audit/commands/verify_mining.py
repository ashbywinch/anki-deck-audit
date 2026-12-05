#!/usr/bin/env python3
"""Verify a mining apply manifest against the live collection.

Checks the things a bad write would break: the new notes exist with their
fields, the word cards are in the word decks, the duplicate mined-sentence
cards are suspended, the contrast cards are in the length-graded decks, and
the templates use top-level TTS.  Exits non-zero with the failures.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.batch import Batch
from anki_deck_audit.mining_apply import (
    LISTENING_ORDS,
    SPEAKING_ORDS,
    SPEAKING_WORDS_DECK,
    WORDS_DECK,
)
from anki_deck_audit.remedy import sentence_deck

CHUNK = 100


def _cards(client: AnkiConnect, note_id: int) -> list[dict[str, Any]]:
    return client.cards_info(client.find_cards(f"nid:{note_id}"))


def _fail(failures: list[str], message: str) -> None:
    failures.append(message)


def _field_values(info: dict[str, Any]) -> dict[str, str]:
    """The field values of one AnkiConnect note-info row."""
    return {name: value["value"] for name, value in info["fields"].items()}


def _note_info(client: Any, note_id: int, failures: list[str], label: str) -> dict[str, Any] | None:
    """The one note-info row, or a recorded failure when Anki no longer has it."""
    info = client.notes_info([note_id])
    if not info:
        _fail(failures, f"{label}: note {note_id} missing")
        return None
    return info[0]


def _deleted_ids(fixes_path: Path | None) -> set[int]:
    if not fixes_path or not fixes_path.exists():
        return set()
    fixes = json.loads(fixes_path.read_text(encoding="utf-8"))
    return {int(note) for item in fixes.get("deleted", []) for note in item["notes"]}


def _verify_created(item: dict[str, Any], client: Any, failures: list[str]) -> None:
    note_id = int(item["note_id"])
    info = _note_info(client, note_id, failures, item["word"])
    if info is None:
        return
    fields = _field_values(info)
    for name in ("Word", "Tag", "First Exs", "First Tra"):
        if not fields.get(name, "").strip():
            _fail(failures, f"{item['word']}: field {name} empty")
    by_ord = {int(card["ord"]): card for card in _cards(client, note_id)}
    _verify_card_decks(by_ord, fields, item["word"], failures)


def _verify_card_decks(
    by_ord: dict[int, dict[str, Any]],
    fields: dict[str, str],
    word: str,
    failures: list[str],
) -> None:
    for ordinal, deck in ((0, WORDS_DECK), (1, SPEAKING_WORDS_DECK)):
        if by_ord.get(ordinal, {}).get("deckName") != deck:
            _fail(failures, f"{word}: ord {ordinal} in {by_ord.get(ordinal, {}).get('deckName')}")
    for ordinal in (2, 3):
        card = by_ord.get(ordinal)
        if card is None or int(card["queue"]) != -1:
            _fail(failures, f"{word}: duplicate ord {ordinal} not suspended")
    for ords, listening in ((LISTENING_ORDS, True), (SPEAKING_ORDS, False)):
        for ordinal, slot in ords.items():
            card = by_ord.get(ordinal)
            if card is None:
                continue
            length = int(fields.get(f"Length {slot}", "0") or 0)
            expected = sentence_deck(length, listening=listening)
            if card["deckName"] != expected:
                _fail(failures, f"{word}: ord {ordinal} in {card['deckName']} != {expected}")


def _verify_updated(item: dict[str, Any], client: Any, failures: list[str]) -> None:
    note_id = int(item["note_id"])
    info = _note_info(client, note_id, failures, f"updated {item['lemma']}")
    if info is None:
        return
    fields = _field_values(info)
    for name in item["fields"]:
        if fields.get(name, "") != item["fields"][name]:
            _fail(failures, f"{item['lemma']}: field {name} not applied")


def _verify_suspended(manifest: dict[str, Any], client: Any, failures: list[str]) -> None:
    for chunk in Batch.chunks(manifest.get("suspended", []), CHUNK):
        states = client.are_suspended(chunk)
        not_suspended = sum(1 for state in states if state is False)
        if not_suspended:
            _fail(failures, f"{not_suspended} manifest cards not suspended")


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
            _fail(failures, f"template {name} has no top-level TTS")
        if "{{#" in template.get("Front", "") and "{{tts" in template.get("Front", ""):
            _fail(failures, f"template {name} wraps TTS in a conditional")
    if "{{tts ru_RU:Word}}" not in templates.get("Speak Word", {}).get("Back", ""):
        _fail(failures, "Speak Word has no top-level word TTS")


def verify(manifest_path: Path, client: Any, fixes_path: Path | None = None) -> list[str]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    failures: list[str] = []
    deleted_ids = _deleted_ids(fixes_path)
    created = [item for item in manifest.get("created", []) if int(item["note_id"]) not in deleted_ids]
    updated = manifest.get("updated", [])

    for item in created:
        _verify_created(item, client, failures)
    for item in updated:
        _verify_updated(item, client, failures)
    _verify_suspended(manifest, client, failures)
    _verify_templates(client, failures)

    print(
        f"verified {len(created)} created, {len(updated)} updated, "
        f"{len(manifest.get('suspended', []))} suspended cards, {len(failures)} failures"
    )
    return failures
