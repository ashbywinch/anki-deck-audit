"""Offline Russian dictionary: stress, English glosses, and aspect partners.

The word deck needs three things the Anki collection cannot supply for a word
it has never seen: a stress mark on the headword, an English meaning, and the
aspect partner that decides which existing note is "related".  The
OpenRussian dictionary data (Badestrand/russian-dictionary, CC BY-SA 4.0)
publishes all three as CSV, including every inflected form with its stress.

The CSVs are large and are therefore *not* committed: ``anki-deck-audit dictionary``
downloads them into ``data/dictionary/`` (gitignored).  Analysis writes the
resolved stress and gloss into its candidate artifact, so an apply run does
not need the dictionary at all.  When it is missing, callers fall back to the
existing note's fields or an unstressed headword.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path


class Dictionary:
    """Lookup wrapper over the loaded OpenRussian entries."""

    ACUTE = "\u0301"
    # The dictionary writes stress as an apostrophe after the stressed vowel
    # (челове'к); Anki stores a combining acute accent after the vowel (челове́к).
    APOSTROPHE = re.compile("['\u2019]")
    STRESS = re.compile(ACUTE)
    LOOKALIKES = str.maketrans("aeopcxykmt", "аеорсхукмт")

    class Entries(dict[str, "Dictionary.Entry"]):
        """The normalized-key -> entry map."""

    class Row(dict[str, str]):
        """One CSV row, keyed by the table's column names."""

    @dataclass(frozen=True)
    class Entry:
        """One dictionary headword with the forms the authoring step needs."""

        bare: str
        accented: str
        translations_en: str
        pos: str
        gender: str | None = None
        aspect: str | None = None
        partner: str | None = None
        indeclinable: bool = False
        forms: dict[str, str] = field(default_factory=dict)

        @property
        def meaning(self) -> str:
            """The first English gloss group, short enough for a card field."""
            group = self.translations_en.split(";")[0].strip()
            return group[:80]

        @property
        def word(self) -> str:
            """The headword with Anki's combining acute stress marks."""
            return Dictionary.stress_marks(self.accented)

        def form(self, name: str) -> str:
            """One inflected form with stress marks, or ``""`` when absent."""
            return Dictionary.stress_marks(self.forms.get(name, ""))

    def __init__(self, entries: Entries | None = None) -> None:
        self.entries: Dictionary.Entries = entries or Dictionary.Entries()

    @classmethod
    def empty(cls) -> Dictionary:
        return cls()

    @classmethod
    def strip_marks(cls, text: str) -> str:
        """Drop both stress notations so a lookup is spelling-only."""
        return cls.STRESS.sub("", cls.APOSTROPHE.sub("", text))

    @classmethod
    def stress_marks(cls, accented: str) -> str:
        """Convert the dictionary's apostrophes to Anki's combining acute."""
        return cls.APOSTROPHE.sub(cls.ACUTE, accented)

    @classmethod
    def normalize(cls, text: str) -> str:
        """Lookup key: lower-case, stress-free, Latin lookalikes repaired."""
        return cls.strip_marks(text).strip().lower().translate(cls.LOOKALIKES)

    @staticmethod
    def _row_forms(row: dict[str, str], skip: set[str]) -> dict[str, str]:
        return {name: value for name, value in row.items() if name not in skip and value}

    @staticmethod
    def _read_csv(path: Path) -> list[Row]:
        if not path.exists():
            return []
        with path.open(encoding="utf-8", newline="") as handle:
            header = handle.readline()
            delimiter = "\t" if "\t" in header else ","
            handle.seek(0)
            return [Dictionary.Row(row) for row in csv.DictReader(handle, delimiter=delimiter)]

    @classmethod
    def load(cls, dir_path: Path) -> Dictionary:
        """Load the four OpenRussian CSVs keyed by stress-free bare form.

        Missing files are skipped: the dictionary is an optional enrichment,
        not a prerequisite for the analysis.  Later files do not overwrite an
        earlier entry, so the richer verb/noun rows win over ``others``.
        """
        entries = cls.Entries()
        tables = (
            ("verbs.csv", "VERB", {"bare", "accented", "translations_en", "translations_de"}),
            ("nouns.csv", "NOUN", {"bare", "accented", "translations_en", "translations_de"}),
            ("adjectives.csv", "ADJF", {"bare", "accented", "translations_en", "translations_de"}),
            ("others.csv", "OTHER", {"bare", "accented", "translations_en", "translations_de"}),
        )
        for filename, pos, skip in tables:
            for row in cls._read_csv(dir_path / filename):
                bare = cls.strip_marks(row.get("bare", "")).strip()
                if not bare:
                    continue
                key = cls.normalize(bare)
                if key in entries:
                    continue
                entries[key] = cls.Entry(
                    bare=bare,
                    accented=row.get("accented", bare),
                    translations_en=row.get("translations_en", ""),
                    pos=pos,
                    gender=row.get("gender") or None,
                    aspect=row.get("aspect") or None,
                    partner=cls.strip_marks(row.get("partner", "")).strip() or None,
                    indeclinable=row.get("indeclinable", "").strip() in {"1", "true", "yes"},
                    forms=cls._row_forms(row, skip),
                )
        return cls(entries)

    def lookup(self, word: str) -> Entry | None:
        return self.entries.get(Dictionary.normalize(word))

    def word(self, word: str) -> str:
        entry = self.lookup(word)
        return entry.word if entry else Dictionary.strip_marks(word).strip().lower()

    def meaning(self, word: str) -> str:
        entry = self.lookup(word)
        return entry.meaning if entry else ""

    def partner(self, word: str) -> str | None:
        entry = self.lookup(word)
        return entry.partner if entry else None

    @staticmethod
    def tag(word: str, pos: str, gender: str | None) -> str:
        """The deck's short tag for a dictionary headword."""
        if pos == "NOUN":
            return {"masc": "nm", "femn": "nf", "neut": "nn"}.get(gender or "", "n-")
        return {
            "VERB": "v",
            "INFN": "v",
            "PRTF": "v",
            "ADJF": "a",
            "ADJS": "a",
            "ADVB": "adv",
            "PREP": "prep",
            "CONJ": "conj",
            "PRCL": "part",
            "NPRO": "pron",
            "NUMR": "num",
            "INTJ": "interj",
        }.get(pos, "n-")
