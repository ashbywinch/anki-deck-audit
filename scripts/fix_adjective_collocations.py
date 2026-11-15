#!/usr/bin/env python3
"""Replace nonsense adjective templates with the first example's collocation.

``антенный дом`` becomes ``антенный кабель`` because the existing first
example already pairs the adjective with a real noun.  The script extracts
that noun, asks pymorphy for the adjective+noun forms in nominative,
genitive and prepositional, and writes simple frames around them.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.mining_apply import note_fields
from anki_deck_audit.morph import paradigm, read_tokens, strip_stress

BAD = re.compile(r"^(Он |Она |Они |Нам нужен |Нам нужна |Нам нужно |Это )")
FRAMES = (
    ("nomn", "У нас есть {adj} {noun}.", "We have one."),
    ("gent", "У нас нет {adj} {noun}.", "We don't have one."),
    ("loct", "Мы говорили о {adj} {noun}.", "We talked about it."),
    ("accs", "Он купил {adj} {noun}.", "He bought one."),
)


def forms_for(lemma: str, pos: str) -> dict[tuple[str, str, str], str]:
    out: dict[tuple[str, str, str], str] = {}
    for form in paradigm(lemma):
        if form.pos != pos or not form.case:
            continue
        key = (form.case, form.gender or "", form.number or "")
        out.setdefault(key, strip_stress(form.text))
    return out


def collocation(first: str, lemma: str) -> tuple[str, str] | None:
    tokens = read_tokens(first)
    target = None
    for index, token in enumerate(tokens):
        if token.normalized == lemma:
            target = index
            break
    if target is None:
        return None
    noun = None
    for offset in range(1, 4):
        for index in (target + offset, target - offset):
            if 0 <= index < len(tokens) and tokens[index].pos == "NOUN":
                noun = tokens[index]
                break
        if noun:
            break
    if noun is None:
        return None
    return noun.normalized, noun.gender or ""


def build(first: str, lemma: str) -> list[tuple[str, str]]:
    pair = collocation(first, lemma)
    if pair is None:
        return []
    noun_lemma, gender = pair
    adjective = forms_for(lemma, "ADJF")
    noun = forms_for(noun_lemma, "NOUN")
    out: list[tuple[str, str]] = []
    for case, frame, translation in FRAMES:
        for number in ("sing", "plur"):
            adj = adjective.get((case, "" if number == "plur" else gender, number))
            noun_form = noun.get((case, "" if number == "plur" else gender, number))
            if adj and noun_form:
                out.append((frame.format(adj=adj, noun=noun_form), translation))
                break
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("selection", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    selection = json.loads(args.selection.read_text(encoding="utf-8"))["updated"]
    client = AnkiConnect()
    live = note_fields(client, [int(item["note_id"]) for item in selection])
    out: dict[str, dict[str, str]] = {}
    changed = 0
    skipped: list[str] = []
    for item in selection:
        note_id = int(item["note_id"])
        fields = live.get(note_id)
        if not fields or fields.get("Tag") not in {"a", "a, n-"}:
            continue
        bad_slots = [
            slot
            for slot, name in ((2, "Second"), (3, "Third"), (4, "Fourth"))
            if BAD.match(fields.get(f"{name} Exs", "").strip())
        ]
        if not bad_slots:
            continue
        replacements = build(fields.get("First Exs", ""), item["lemma"])
        if not replacements:
            skipped.append(f"{fields.get('Word', note_id)}: no noun collocation in first example")
            continue
        patch: dict[str, str] = {}
        for slot, (text, translation) in zip(bad_slots, replacements, strict=False):
            name = {2: "Second", 3: "Third", 4: "Fourth"}[slot]
            patch[f"{name} Exs"] = text
            patch[f"{name} Tra"] = translation
            patch[f"Length {slot}"] = str(len(text))
            changed += 1
        if patch:
            out[str(note_id)] = patch
    args.out.write_text(json.dumps({"sentences": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"rewrote {changed} adjective slots in {len(out)} notes; skipped {len(skipped)}")
    for item in skipped[:20]:
        print(f"  SKIP {item}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
