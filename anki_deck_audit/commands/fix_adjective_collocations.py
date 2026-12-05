#!/usr/bin/env python3
"""Replace nonsense adjective templates with the first example's collocation.

``антенный дом`` becomes ``антенный кабель`` because the existing first
example already pairs the adjective with a real noun.  The script extracts
that noun, asks pymorphy for the adjective+noun forms in nominative,
genitive and prepositional, and writes simple frames around them.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.mining_apply import MiningApply
from anki_deck_audit.morphology import Morphology


@dataclass(frozen=True)
class FixAdjectiveCollocations:
    """The module's operations, one class."""

    lang: str = "ru"

    COLLOCATION_WINDOW = 4
    BAD = re.compile(r"^(Он |Она |Они |Нам нужен |Нам нужна |Нам нужно |Это )")
    FRAMES = (
        ("nomn", "У нас есть {adj} {noun}.", "We have one."),
        ("gent", "У нас нет {adj} {noun}.", "We don't have one."),
        ("loct", "Мы говорили о {adj} {noun}.", "We talked about it."),
        ("accs", "Он купил {adj} {noun}.", "He bought one."),
    )

    @staticmethod
    def forms_for(lemma: str, pos: str) -> dict[tuple[str, str, str], str]:
        out: dict[tuple[str, str, str], str] = {}
        for form in Morphology.paradigm(lemma):
            if form.pos != pos or not form.case:
                continue
            key = (form.case, form.gender or "", form.number or "")
            out.setdefault(key, Morphology.strip_stress(form.text))
        return out

    class Pair(NamedTuple):
        noun: str
        gender: str

    class Draft(NamedTuple):
        ru: str
        en: str

    @staticmethod
    def collocation(first: str, lemma: str) -> Pair | None:
        tokens = Morphology.read_tokens(first)
        target = None
        for index, token in enumerate(tokens):
            if token.normalized == lemma:
                target = index
                break
        if target is None:
            return None
        noun = FixAdjectiveCollocations._nearby_noun(tokens, target)
        if noun is None:
            return None
        return FixAdjectiveCollocations.Pair(noun=noun.normalized, gender=noun.gender or "")

    @staticmethod
    def _nearby_noun(tokens: list[Any], target: int) -> Any | None:
        """The nearest noun to ``target``, searching outwards on both sides."""
        for offset in range(1, FixAdjectiveCollocations.COLLOCATION_WINDOW):
            for index in (target + offset, target - offset):
                if 0 <= index < len(tokens) and tokens[index].pos == "NOUN":
                    return tokens[index]
        return None

    @staticmethod
    def build(first: str, lemma: str) -> list[Draft]:
        pair = FixAdjectiveCollocations.collocation(first, lemma)
        if pair is None:
            return []
        noun_lemma, gender = pair
        adjective = FixAdjectiveCollocations.forms_for(lemma, "ADJF")
        noun = FixAdjectiveCollocations.forms_for(noun_lemma, "NOUN")
        out: list[FixAdjectiveCollocations.Draft] = []
        for case, frame, translation in FixAdjectiveCollocations.FRAMES:
            for number in ("sing", "plur"):
                adj = adjective.get((case, "" if number == "plur" else gender, number))
                noun_form = noun.get((case, "" if number == "plur" else gender, number))
                if adj and noun_form:
                    out.append(FixAdjectiveCollocations.Draft(ru=frame.format(adj=adj, noun=noun_form), en=translation))
                    break
        return out

    @staticmethod
    def fix_adjectives(*, selection_path: Path, out_path: Path) -> int:
        selection = json.loads(selection_path.read_text(encoding="utf-8"))["updated"]
        client = AnkiConnect()
        live = MiningApply.note_fields(client, [int(item["note_id"]) for item in selection])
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
                if FixAdjectiveCollocations.BAD.match(fields.get(f"{name} Exs", "").strip())
            ]
            if not bad_slots:
                continue
            replacements = FixAdjectiveCollocations.build(fields.get("First Exs", ""), item["lemma"])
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
        out_path.write_text(json.dumps({"sentences": out}, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"rewrote {changed} adjective slots in {len(out)} notes; skipped {len(skipped)}")
        for item in skipped[:20]:
            print(f"  SKIP {item}")
        return 0
