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
from typing import Any, NamedTuple, TypedDict

from anki_deck_audit.mining import Mining
from anki_deck_audit.morphology import Morphology
from anki_deck_audit.remedy import Remedy
from anki_deck_audit.sentences import Sentences


@dataclass(frozen=True)
class AuditExamples:
    """The read-only example-quality audit of the vocabulary deck."""

    lang: str = "ru"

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

    @staticmethod
    def _is_generated(ru: str, en: str, meaning: str, tag: str) -> bool:
        """A frame plus a canned translation that carries the whole gloss."""
        if not AuditExamples.FRAME.match(ru.strip()) or not AuditExamples.CANNED_ENGLISH.match(en.strip()):
            return False
        if en.strip().lower() == "a simple example.":
            return True
        if tag not in AuditExamples.NOUNISH_TAGS or not meaning.strip():
            return False
        return meaning.strip().lower() in en.strip().lower()

    class NoteRef(TypedDict):
        word: str
        tag: str

    class Sample(TypedDict):
        word: str
        slot: str
        text: str

    class Samples(dict[str, list["AuditExamples.Sample"]]):
        """Defect class -> bounded samples."""

    class Report(TypedDict):
        notes: int
        example_slots: int
        counts: dict[str, int]
        samples: Any

    class Loaded(NamedTuple):
        notes: list[Any]
        cards_by_note: dict[int, list[Any]]

    @dataclass
    class _Tally:
        """Counts and bounded samples for every defect class."""

        sample: int
        counts: Counter[str] = field(default_factory=Counter)
        samples: Any = field(default_factory=dict)

        def flag(self, kind: str, note: AuditExamples.NoteRef, slot: str, text: str) -> None:
            self.counts[kind] += 1
            bucket = self.samples.setdefault(kind, [])
            if len(bucket) < self.sample:
                bucket.append(AuditExamples.Sample(word=note["word"], slot=slot, text=text))

    @staticmethod
    def _load(client: Any, note_ids: list[int]) -> AuditExamples.Loaded:
        """Every note and every card, keyed by note id, in chunked calls."""
        notes: list[dict] = [
            item
            for start in range(0, len(note_ids), AuditExamples.NOTE_INFO_CHUNK)
            for item in client.notes_info(note_ids[start : start + AuditExamples.NOTE_INFO_CHUNK])
        ]
        card_ids: list[int] = [
            card
            for start in range(0, len(note_ids), AuditExamples.CARD_QUERY_CHUNK)
            for card in client.find_cards(
                " or ".join(f"nid:{note_id}" for note_id in note_ids[start : start + AuditExamples.CARD_QUERY_CHUNK])
            )
        ]
        cards_by_note: dict[int, list[dict[str, Any]]] = {}
        for start in range(0, len(card_ids), AuditExamples.CARD_INFO_CHUNK):
            for card in client.cards_info(card_ids[start : start + AuditExamples.CARD_INFO_CHUNK]):
                cards_by_note.setdefault(int(card["note"]), []).append(card)
        return AuditExamples.Loaded(notes=notes, cards_by_note=cards_by_note)

    @staticmethod
    def _audit_slots(
        fields: dict[str, str],
        note: AuditExamples.NoteRef,
        tally: AuditExamples._Tally,
    ) -> int:
        """Flag the defect classes inside one note's four example slots."""
        ru_values = {slot: fields.get(f"{slot} Exs", "").strip() for slot in AuditExamples.SLOTS}
        en_values = {slot: fields.get(f"{slot} Tra", "").strip() for slot in AuditExamples.SLOTS}
        seen_ru: set[str] = set()
        seen_en: set[str] = set()
        for slot in AuditExamples.SLOTS:
            ru, en = ru_values[slot], en_values[slot]
            if not ru:
                continue
            if "\u0301" in ru:
                tally.flag(kind="stress", note=note, slot=slot, text=ru)
            if AuditExamples._is_generated(ru, en, fields.get("Meaning", ""), note["tag"]):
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

    @staticmethod
    def _audit_paradigm(note: AuditExamples.NoteRef, tally: AuditExamples._Tally) -> None:
        lemma = Mining.headword_lemma(note["word"], note["tag"])
        family = Sentences.tag_pos_family(note["tag"])
        if not lemma or not family:
            return
        forms = Morphology.paradigm(lemma)
        if not forms or forms[0].pos not in family:
            tally.flag(kind="paradigm_mismatch", note=note, slot="—", text=lemma)

    @staticmethod
    def _audit_cards(
        info: Any,
        cards_by_note: dict[int, list[dict[str, Any]]],
        fields: dict[str, str],
        note: AuditExamples.NoteRef,
        tally: AuditExamples._Tally,
    ) -> None:
        for card in cards_by_note.get(int(info["noteId"]), []):
            ordinal = int(card["ord"])
            slot = AuditExamples.LISTENING_ORDS.get(ordinal) or AuditExamples.SPEAKING_ORDS.get(ordinal)
            if slot is None:
                continue
            length = int(fields.get(f"Length {slot}", "0") or 0)
            expected = Remedy.sentence_deck(length, listening=ordinal in AuditExamples.LISTENING_ORDS)
            if card["deckName"] != expected:
                tally.flag(
                    kind="band_mismatch",
                    note=note,
                    slot=AuditExamples.SLOTS[slot - 1],
                    text=f"{card['deckName']} != {expected}",
                )
            if int(card["reps"]) > 0:
                tally.counts["reviewed_slots"] += 1

    @staticmethod
    def audit_examples(
        *,
        client: Any,
        deck: str = WORDS_DECK,
        sample: int = 10,
    ) -> AuditExamples.Report:
        """Return counts and samples for every example-quality defect class."""
        note_ids = client.find_notes(f'deck:"{deck}"')
        notes, cards_by_note = AuditExamples._load(client, note_ids)
        tally = AuditExamples._Tally(sample=sample)
        total_slots = 0
        for info in notes:
            fields = {name: value["value"] for name, value in info["fields"].items()}
            note = AuditExamples.NoteRef(word=fields.get("Word", ""), tag=fields.get("Tag", ""))
            total_slots += AuditExamples._audit_slots(fields, note, tally)
            AuditExamples._audit_paradigm(note, tally)
            AuditExamples._audit_cards(info, cards_by_note, fields, note, tally)

        return AuditExamples.Report(
            notes=len(notes),
            example_slots=total_slots,
            counts=dict(tally.counts),
            samples=tally.samples,
        )

    @staticmethod
    def render_report(report: AuditExamples.Report) -> str:
        counts = report["counts"]
        lines = [
            f"notes: {report['notes']}",
            f"example slots: {report['example_slots']}",
            "",
            "| class | count |",
            "|---|---|",
        ]
        for kind in sorted(counts):
            lines.append(f"| {kind} | {counts[kind]} |")
        samples = report["samples"]
        for kind in sorted(samples):
            lines.append("")
            lines.append(f"### {kind}")
            for item in samples[kind]:
                lines.append(f"- {item['word']} [{item['slot']}]: {item['text']}")
        return "\n".join(lines) + "\n"

    @staticmethod
    def write_report(report: AuditExamples.Report, out: Path) -> Path:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return out
