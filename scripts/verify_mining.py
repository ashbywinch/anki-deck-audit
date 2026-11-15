#!/usr/bin/env python3
"""Verify a mining apply manifest against the live collection.

Checks the things a bad write would break: the new notes exist with their
fields, the word cards are in the word decks, the duplicate mined-sentence
cards are suspended, the contrast cards are in the length-graded decks, and
the templates use top-level TTS.  Exits non-zero with the failures.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.mining_apply import (
    LISTENING_ORDS,
    SPEAKING_ORDS,
    SPEAKING_WORDS_DECK,
    WORDS_DECK,
)
from anki_deck_audit.remedy import sentence_deck

CHUNK = 100


def _chunks(items: list[int], size: int = CHUNK) -> list[list[int]]:
    return [items[index : index + size] for index in range(0, len(items), size)]


def _cards(client: AnkiConnect, note_id: int) -> list[dict[str, Any]]:
    return client.cards_info(client.find_cards(f"nid:{note_id}"))


def _fail(failures: list[str], message: str) -> None:
    failures.append(message)


def verify(manifest_path: Path, client: AnkiConnect, fixes_path: Path | None = None) -> list[str]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    failures: list[str] = []
    deleted_ids: set[int] = set()
    if fixes_path and fixes_path.exists():
        fixes = json.loads(fixes_path.read_text(encoding="utf-8"))
        for item in fixes.get("deleted", []):
            deleted_ids.update(int(note) for note in item["notes"])
    created = [item for item in manifest.get("created", []) if int(item["note_id"]) not in deleted_ids]
    updated = manifest.get("updated", [])

    for item in created:
        note_id = int(item["note_id"])
        info = client.notes_info([note_id])
        if not info:
            _fail(failures, f"{item['word']}: note {note_id} missing")
            continue
        fields = {name: value["value"] for name, value in info[0]["fields"].items()}
        for name in ("Word", "Tag", "First Exs", "First Tra"):
            if not fields.get(name, "").strip():
                _fail(failures, f"{item['word']}: field {name} empty")
        cards = _cards(client, note_id)
        by_ord = {int(card["ord"]): card for card in cards}
        if by_ord.get(0, {}).get("deckName") != WORDS_DECK:
            _fail(failures, f"{item['word']}: ord 0 in {by_ord.get(0, {}).get('deckName')}")
        if by_ord.get(1, {}).get("deckName") != SPEAKING_WORDS_DECK:
            _fail(failures, f"{item['word']}: ord 1 in {by_ord.get(1, {}).get('deckName')}")
        for ordinal in (2, 3):
            card = by_ord.get(ordinal)
            if card is None or int(card["queue"]) != -1:
                _fail(failures, f"{item['word']}: duplicate ord {ordinal} not suspended")
        for ordinal, slot in LISTENING_ORDS.items():
            card = by_ord.get(ordinal)
            if card is None:
                continue
            length = int(fields.get(f"Length {slot}", "0") or 0)
            expected = sentence_deck(length, listening=True)
            if card["deckName"] != expected:
                _fail(failures, f"{item['word']}: ord {ordinal} in {card['deckName']} != {expected}")
        for ordinal, slot in SPEAKING_ORDS.items():
            card = by_ord.get(ordinal)
            if card is None:
                continue
            length = int(fields.get(f"Length {slot}", "0") or 0)
            expected = sentence_deck(length, listening=False)
            if card["deckName"] != expected:
                _fail(failures, f"{item['word']}: ord {ordinal} in {card['deckName']} != {expected}")

    for item in updated:
        note_id = int(item["note_id"])
        info = client.notes_info([note_id])
        if not info:
            _fail(failures, f"{item['lemma']}: updated note {note_id} missing")
            continue
        fields = {name: value["value"] for name, value in info[0]["fields"].items()}
        for name in item["fields"]:
            if fields.get(name, "") != item["fields"][name]:
                _fail(failures, f"{item['lemma']}: field {name} not applied")

    suspended = manifest.get("suspended", [])
    for chunk in _chunks(suspended):
        states = client.are_suspended(chunk)
        if any(state is False for state in states):
            _fail(failures, f"{sum(1 for state in states if state is False)} manifest cards not suspended")

    templates = client.model_templates("Russian Vocabulary")
    for name in ("Listening", "Speaking", "Listening2", "Speaking2", "Listening3", "Speaking3", "Listening4", "Speaking4"):
        template = templates.get(name, {})
        if "{{tts ru_RU:" not in template.get("Front", "") + template.get("Back", ""):
            _fail(failures, f"template {name} has no top-level TTS")
        if "{{#" in template.get("Front", "") and "{{tts" in template.get("Front", ""):
            _fail(failures, f"template {name} wraps TTS in a conditional")
    if "{{tts ru_RU:Word}}" not in templates.get("Speak Word", {}).get("Back", ""):
        _fail(failures, "Speak Word has no top-level word TTS")

    print(
        f"verified {len(created)} created, {len(updated)} updated, "
        f"{len(suspended)} suspended cards, {len(failures)} failures"
    )
    return failures


def main() -> int:
    if len(sys.argv) not in (2, 3):
        raise SystemExit("usage: verify_mining.py <manifest.json> [fixes.json]")
    fixes = Path(sys.argv[2]) if len(sys.argv) == 3 else None
    failures = verify(Path(sys.argv[1]), AnkiConnect(), fixes)
    for failure in failures[:50]:
        print(f"  FAIL {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
