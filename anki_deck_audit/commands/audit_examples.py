"""Read-only audit of the vocabulary deck's example sentences.

Reports the defect classes that repair batches target: stress marks, generated
filler, tag-vs-paradigm mismatches, length-band mismatches, duplicate text, and
example slots that already have review history.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from anki_deck_audit.mining import headword_lemma
from anki_deck_audit.morphology import Morphology
from anki_deck_audit.remedy import sentence_deck
from anki_deck_audit.sentences import Sentences

WORDS_DECK = "_Русский Язык::Аудирование (Слова)"
SLOTS = ("First", "Second", "Third", "Fourth")
NOTE_INFO_CHUNK = 200
CARD_QUERY_CHUNK = 100
CARD_INFO_CHUNK = 200
LISTENING_ORDS = {4: 2, 6: 3, 8: 4}
SPEAKING_ORDS = {5: 2, 7: 3, 9: 4}
FRAME = re.compile(
    r"^(У меня нет|Я вижу|Мы говорим о|Мы говорим об|Он гордится|"
    r"Я дал это|Мне нравится|Мне нравятся|Он говорил)\b"
)
CANNED_ENGLISH = re.compile(
    r"^(A simple example\.|I don't have |I see the |We talk about |He is proud of |I gave it to the |You see the )",
    re.I,
)


NOUNISH_TAGS = frozenset({"nm", "nf", "nn", "nc", "n-", "n", "adv", "a", "a, n-"})


def _is_generated(ru: str, en: str, meaning: str, tag: str) -> bool:
    """A frame plus a canned translation that carries the whole gloss."""
    if not FRAME.match(ru.strip()) or not CANNED_ENGLISH.match(en.strip()):
        return False
    if en.strip().lower() == "a simple example.":
        return True
    if tag not in NOUNISH_TAGS or not meaning.strip():
        return False
    return meaning.strip().lower() in en.strip().lower()


@dataclass
class _Tally:
    """Counts and bounded samples for every defect class."""

    sample: int
    counts: Counter[str] = field(default_factory=Counter)
    samples: dict[str, list[dict[str, str]]] = field(default_factory=dict)

    def flag(self, kind: str, note: dict[str, str], slot: str, text: str) -> None:
        self.counts[kind] += 1
        bucket = self.samples.setdefault(kind, [])
        if len(bucket) < self.sample:
            bucket.append({"word": note["word"], "slot": slot, "text": text})


def _load(client: Any, note_ids: list[int]) -> tuple[list[dict], dict[int, list[dict[str, Any]]]]:
    """Every note and every card, keyed by note id, in chunked calls."""
    notes: list[dict] = [
        item
        for start in range(0, len(note_ids), NOTE_INFO_CHUNK)
        for item in client.notes_info(note_ids[start : start + NOTE_INFO_CHUNK])
    ]
    card_ids: list[int] = [
        card
        for start in range(0, len(note_ids), CARD_QUERY_CHUNK)
        for card in client.find_cards(
            " or ".join(f"nid:{note_id}" for note_id in note_ids[start : start + CARD_QUERY_CHUNK])
        )
    ]
    cards_by_note: dict[int, list[dict[str, Any]]] = {}
    for start in range(0, len(card_ids), CARD_INFO_CHUNK):
        for card in client.cards_info(card_ids[start : start + CARD_INFO_CHUNK]):
            cards_by_note.setdefault(int(card["note"]), []).append(card)
    return notes, cards_by_note


def _audit_slots(
    fields: dict[str, str],
    note: dict[str, str],
    tally: _Tally,
) -> int:
    """Flag the defect classes inside one note's four example slots."""
    ru_values = {slot: fields.get(f"{slot} Exs", "").strip() for slot in SLOTS}
    en_values = {slot: fields.get(f"{slot} Tra", "").strip() for slot in SLOTS}
    seen_ru: set[str] = set()
    seen_en: set[str] = set()
    for slot in SLOTS:
        ru, en = ru_values[slot], en_values[slot]
        if not ru:
            continue
        if "\u0301" in ru:
            tally.flag(kind="stress", note=note, slot=slot, text=ru)
        if _is_generated(ru, en, fields.get("Meaning", ""), note["tag"]):
            tally.flag(kind="generated_filler", note=note, slot=slot, text=ru)
        if "это" in Morphology.normalized_words(ru):
            tally.flag(kind="exact_eto", note=note, slot=slot, text=ru)
        if ru in seen_ru:
            tally.flag(kind="duplicate_ru", note=note, slot=slot, text=ru)
        if en in seen_en:
            tally.flag(kind="duplicate_en", note=note, slot=slot, text=en)
        seen_ru.add(ru)
        seen_en.add(en)
    return sum(1 for value in ru_values.values() if value)


def _audit_paradigm(note: dict[str, str], tally: _Tally) -> None:
    lemma = headword_lemma(note["word"], note["tag"])
    family = Sentences.tag_pos_family(note["tag"])
    if not lemma or not family:
        return
    forms = Morphology.paradigm(lemma)
    if not forms or forms[0].pos not in family:
        tally.flag(kind="paradigm_mismatch", note=note, slot="—", text=lemma)


def _audit_cards(
    info: dict[str, Any],
    cards_by_note: dict[int, list[dict[str, Any]]],
    fields: dict[str, str],
    note: dict[str, str],
    tally: _Tally,
) -> None:
    for card in cards_by_note.get(int(info["noteId"]), []):
        ordinal = int(card["ord"])
        slot = LISTENING_ORDS.get(ordinal) or SPEAKING_ORDS.get(ordinal)
        if slot is None:
            continue
        length = int(fields.get(f"Length {slot}", "0") or 0)
        expected = sentence_deck(length, listening=ordinal in LISTENING_ORDS)
        if card["deckName"] != expected:
            tally.flag(
                kind="band_mismatch",
                note=note,
                slot=SLOTS[slot - 1],
                text=f"{card['deckName']} != {expected}",
            )
        if int(card["reps"]) > 0:
            tally.counts["reviewed_slots"] += 1


def audit_examples(
    *,
    client: Any,
    deck: str = WORDS_DECK,
    sample: int = 10,
) -> dict[str, object]:
    """Return counts and samples for every example-quality defect class."""
    note_ids = client.find_notes(f'deck:"{deck}"')
    notes, cards_by_note = _load(client, note_ids)
    tally = _Tally(sample=sample)
    total_slots = 0
    for info in notes:
        fields = {name: value["value"] for name, value in info["fields"].items()}
        note = {"word": fields.get("Word", ""), "tag": fields.get("Tag", "")}
        total_slots += _audit_slots(fields, note, tally)
        _audit_paradigm(note, tally)
        _audit_cards(info, cards_by_note, fields, note, tally)

    return {
        "notes": len(notes),
        "example_slots": total_slots,
        "counts": dict(tally.counts),
        "samples": tally.samples,
    }


def render_report(report: dict[str, object]) -> str:
    counts = cast(dict[str, int], report["counts"])
    lines = [
        f"notes: {report['notes']}",
        f"example slots: {report['example_slots']}",
        "",
        "| class | count |",
        "|---|---|",
    ]
    for kind in sorted(counts):
        lines.append(f"| {kind} | {counts[kind]} |")
    samples = cast(dict[str, list[dict[str, str]]], report["samples"])
    for kind in sorted(samples):
        lines.append("")
        lines.append(f"### {kind}")
        for item in samples[kind]:
            lines.append(f"- {item['word']} [{item['slot']}]: {item['text']}")
    return "\n".join(lines) + "\n"


def write_report(report: dict[str, object], out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return out
