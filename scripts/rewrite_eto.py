#!/usr/bin/env python3
"""Rewrite the last generated ``это`` slots without inventing new vocabulary.

Only two patterns remain after the corpus pass: the transitive past
``Вчера он … это.`` and the adjective ``Это … дом/книга/окно.``.  The first
gets a pronoun object (``его``); the second gets a natural need frame that
agrees with the noun.  This is a fallback for words the corpus did not have,
not a replacement for the corpus pass.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.mining_apply import note_fields

VERB_PAST = re.compile(r"^Вчера (он|она|они) (.+) это\.$")
ADJ_THIS = re.compile(r"^Это (.+) (дом|книга|окно)\.$")
NEED = {"дом": "Нам нужен", "книга": "Нам нужна", "окно": "Нам нужно"}


def rewrite(text: str) -> str | None:
    match = VERB_PAST.match(text)
    if match:
        return f"Вчера {match.group(1)} {match.group(2)} его."
    match = ADJ_THIS.match(text)
    if match:
        adjective, noun = match.groups()
        return f"{NEED[noun]} {adjective} {noun}."
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("selection", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    client = AnkiConnect()
    selection = json.loads(args.selection.read_text(encoding="utf-8"))["updated"]
    note_ids = [int(item["note_id"]) for item in selection]
    live = note_fields(client, note_ids)
    out: dict[str, dict[str, str]] = {}
    changed = 0
    skipped: list[str] = []
    for item in selection:
        note_id = int(item["note_id"])
        fields = live.get(note_id)
        if not fields:
            continue
        patch: dict[str, str] = {}
        for slot, name in ((2, "Second"), (3, "Third"), (4, "Fourth")):
            text = fields.get(f"{name} Exs", "").strip()
            if "это" not in {token.lower().strip(".,!?;:") for token in text.split()}:
                continue
            rewritten = rewrite(text)
            if rewritten is None:
                skipped.append(f"{fields.get('Word', note_id)}: {text}")
                continue
            patch[f"{name} Exs"] = rewritten
            patch[f"{name} Tra"] = "A simple example."
            patch[f"Length {slot}"] = str(len(rewritten))
            changed += 1
        if patch:
            out[str(note_id)] = patch
    args.out.write_text(json.dumps({"sentences": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"rewrote {changed} slots in {len(out)} notes; skipped {len(skipped)}")
    for item in skipped[:20]:
        print(f"  SKIP {item}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
