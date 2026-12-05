"""Apply authored Sentence Mining sets to the live collection.

Every mutation goes through :class:`anki_deck_audit.deck_changes.DeckChanges`:
back up the affected decks, update the sentence templates to top-level TTS,
add the new vocabulary notes, patch the existing weak notes, route the new
cards by length, suspend the duplicate mined-sentence cards, and record a
manifest.  ``--dry-run`` validates the whole batch and prints the exact
delta without writing.

The quality gate is the same one Phase 6 used
(:func:`anki_deck_audit.sentences.validate`); nothing is written while a
finding stands.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple, TypedDict

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.deck_changes import DeckChanges
from anki_deck_audit.mining import Mining
from anki_deck_audit.mining_author import MiningAuthor
from anki_deck_audit.pull import Pull
from anki_deck_audit.remedy import Remedy
from anki_deck_audit.sentences import Sentences
from anki_deck_audit.shared.batch import Batch


@dataclass(frozen=True)
class MiningApply:
    """The validated batch write: plan, dry-run, write, route, manifest."""

    lang: str = "ru"

    MODEL = "Russian Vocabulary"
    WORDS_DECK = "_Русский Язык::Аудирование (Слова)"
    MINING_DECK = "_Русский Язык::Аудирование::1.5 Sentence Mining"
    SLOT_ORDS = {1: (2, 3), 2: (4, 5), 3: (6, 7), 4: (8, 9)}
    SPEAKING_WORDS_DECK = "_Русский Язык::Говорение::0. Words"
    LISTENING_ROOT = "_Русский Язык::Аудирование"
    SPEAKING_ROOT = "_Русский Язык::Говорение"
    DEFAULT_DECK = "Default"
    SLOT_NAMES = ("First", "Second", "Third", "Fourth")
    LISTENING_ORDS = {2: 1, 4: 2, 6: 3, 8: 4}
    SPEAKING_ORDS = {3: 1, 5: 2, 7: 3, 9: 4}
    DUPLICATE_ORDS = {2, 3}
    NOTE_CHUNK = 50
    INFO_CHUNK = 100
    CARD_CHUNK = 200

    class MiningBlockedError(RuntimeError):
        """The batch failed the quality gate; nothing was written."""

        def __init__(self, findings: list[str]) -> None:
            self.findings: list[str] = findings
            super().__init__(f"{len(findings)} findings, nothing written: {'; '.join(findings[:3])}")

    class MiningVerificationError(RuntimeError):
        """The writes landed but the collection does not show the expected result."""

        def __init__(self, message: str, manifest: Path) -> None:
            self.manifest: Path = manifest
            super().__init__(f"{message}; state recorded in {manifest}")

    @dataclass(frozen=True)
    class MiningApplyReport:
        dry_run: bool
        created: int
        updated: int
        cards_moved: dict[str, int]
        cards_suspended: int
        templates_written: tuple[str, ...]
        skipped_existing: tuple[str, ...]
        manifest: Path | None

        def lines(self) -> list[str]:
            mode = "DRY RUN — nothing written" if self.dry_run else "applied"
            lines = [
                f"{mode}: {self.created} new notes, {self.updated} updated notes, "
                f"{self.cards_suspended} duplicate cards suspended"
            ]
            if self.templates_written:
                lines.append(f"  templates written: {', '.join(self.templates_written)}")
            for deck, count in sorted(self.cards_moved.items()):
                lines.append(f"  {count:4d} cards -> {deck}")
            if self.skipped_existing:
                lines.append(f"  skipped {len(self.skipped_existing)} already-present words")
            if self.manifest:
                lines.append(f"  manifest: {self.manifest}")
            return lines

    @dataclass(frozen=True)
    class RouteOptions:
        """How a routing pass should behave."""

        dry_run: bool
        words_deck: str = "_Русский Язык::Аудирование (Слова)"

    @dataclass(frozen=True)
    class SuspendOptions:
        """Inputs for a duplicate-suspension pass."""

        dry_run: bool
        backup_dir: Path
        out_manifest: Path
        words_deck: str = "_Русский Язык::Аудирование (Слова)"
        mining_deck: str = "_Русский Язык::Аудирование::1.5 Sentence Mining"

    @dataclass(frozen=True)
    class AmendOptions:
        """Inputs for suspending the word cards a batch amended."""

        dry_run: bool
        backup_dir: Path
        out_manifest: Path
        words_deck: str = "_Русский Язык::Аудирование (Слова)"
        include_created: bool = False

    @dataclass(frozen=True)
    class MiningApplyOptions:
        """Everything a mining batch write needs besides the sets."""

        dry_run: bool
        backup_dir: Path
        manifest_path: Path
        model: str = "Russian Vocabulary"
        words_deck: str = "_Русский Язык::Аудирование (Слова)"
        speaking_words_deck: str = "_Русский Язык::Говорение::0. Words"

    class NoteFields(dict[str, str]):
        """The 16 fields of a new vocabulary note."""

        def __init__(self, **values: str) -> None:
            super().__init__(values)

    class RouteResult(NamedTuple):
        by_deck: dict[str, list[int]]
        to_suspend: list[int]

    class Collision(TypedDict):
        note_id: int
        word: str
        slot: int
        sentence: str
        card: int

    class Collisions(NamedTuple):
        collisions: list[MiningApply.Collision]
        to_suspend: list[int]

    class ActiveCards(NamedTuple):
        ord0: list[Pull.Card]
        active: list[int]

    class DuplicateManifest(TypedDict):
        applied: str
        source_manifest: str
        duplicates: list[Any]
        suspended: int
        backups: list[str]

    class AmendManifest(TypedDict):
        applied: str
        source_manifest: str
        notes: int
        ord0_cards: int
        already_suspended: int
        suspended: int
        backups: list[str]

    class CreatedNote(NamedTuple):
        mining_set: MiningAuthor.MiningSet
        note_id: int

    class UpdatedNote(NamedTuple):
        mining_set: MiningAuthor.MiningSet
        patch: dict[str, str]

    class FixesManifest(TypedDict):
        applied: str
        fixes: str
        updated: list[Any]
        updated_words: list[Any]
        updated_sentences: list[Any]
        deleted: list[Any]
        missing: list[str]

    class TemplateManifest(TypedDict):
        applied: str
        model: str
        templates_written: list[str]

    class WordFix(TypedDict):
        note_id: int
        word: str

    class SentenceFix(TypedDict):
        note_id: int
        fields: dict[str, str]

    class MeaningFix(TypedDict):
        word: str
        meaning: str
        notes: list[int]

    class DeleteFix(TypedDict):
        word: str
        notes: list[int]

    class CreatedRecord(TypedDict):
        note_id: int
        lemma: str
        word: str
        classification: str
        fields: Any
        cards: list[int]

    class UpdatedRecord(TypedDict):
        note_id: int
        lemma: str
        fields: dict[str, str]
        new_cards: list[int]

    class BatchManifest(TypedDict):
        applied: str
        model: str
        backups: list[str]
        templates_written: list[str]
        created: list[Any]
        updated: list[Any]
        moved: dict[str, int]
        suspended: list[int]
        skipped_existing: list[str]

    @staticmethod
    def load_mining_sets(dir_path: Path) -> list[MiningAuthor.MiningSet]:
        """Every set in every ``*.json`` under ``dir_path``, sorted by filename."""
        return Batch.load_sets(dir_path, MiningAuthor.MiningSet.from_payload, skip=lambda item: "lemma" not in item)

    class SlotFields(NamedTuple):
        """The three model fields one sentence slot owns."""

        exs: str
        tra: str
        length: str

    @staticmethod
    def _slot_fields(slot: int) -> MiningApply.SlotFields:
        name = MiningApply.SLOT_NAMES[slot - 1]
        return MiningApply.SlotFields(exs=f"{name} Exs", tra=f"{name} Tra", length=f"Length {slot}")

    @staticmethod
    def new_note_fields(mining_set: MiningAuthor.MiningSet) -> MiningApply.NoteFields:
        """All fields for a new vocabulary note, with lengths for every slot."""
        fields = MiningApply.NoteFields(
            Frequency="0",
            Word=mining_set.word,
            Meaning=mining_set.meaning,
            Tag=mining_set.tag,
        )
        fields["First Exs"] = mining_set.first_ru
        fields["First Tra"] = mining_set.first_en
        fields["Length 1"] = str(len(mining_set.first_ru))
        for slot in (2, 3, 4):
            exs, tra, length = MiningApply._slot_fields(slot)
            fields[exs] = ""
            fields[tra] = ""
            fields[length] = "0"
        for sentence in mining_set.sentences:
            exs, tra, length = MiningApply._slot_fields(sentence.slot)
            fields[exs] = sentence.ru
            fields[tra] = sentence.en
            fields[length] = str(len(sentence.ru))
        return fields

    @staticmethod
    def patch_fields(mining_set: MiningAuthor.MiningSet) -> dict[str, str]:
        """The field patch for an existing weak note — only the filled slots."""
        fields: dict[str, str] = {}
        for sentence in mining_set.sentences:
            exs, tra, length = MiningApply._slot_fields(sentence.slot)
            fields[exs] = sentence.ru
            fields[tra] = sentence.en
            fields[length] = str(len(sentence.ru))
        return fields

    @staticmethod
    def synthetic_fields(mining_set: MiningAuthor.MiningSet) -> dict[str, str]:
        return MiningApply.new_note_fields(mining_set)

    _CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")

    @staticmethod
    def _trusted_findings(mining_set: MiningAuthor.MiningSet) -> list[str]:
        """Checks for a manually authored word pymorphy cannot parse.

        The strict gate needs pymorphy to recognise every form; a handful of
        colloquial words (``напряг``) and one-slot adjective amendments cannot
        satisfy that.  Their sets are marked ``trusted`` and still must be short,
        non-empty, duplicate-free, and English-only on the translation side.
        """
        findings: list[str] = []
        if mining_set.note_id is None and not mining_set.first_ru.strip():
            findings.append(f"{mining_set.word}: trusted new note has no first example")
        seen_ru = {mining_set.first_ru.strip()} if mining_set.first_ru.strip() else set()
        seen_en = {mining_set.first_en.strip()} if mining_set.first_en.strip() else set()
        for sentence in mining_set.sentences:
            if not sentence.ru.strip() or not sentence.en.strip():
                findings.append(f"{mining_set.word}: empty trusted sentence")
                continue
            if len(sentence.ru) > Sentences.MAX_CHARS or len(sentence.ru.split()) > Sentences.MAX_WORDS:
                findings.append(f"{mining_set.word}: trusted sentence too long")
            if MiningApply._CYRILLIC_RE.search(sentence.en):
                findings.append(f"{mining_set.word}: trusted English side has Cyrillic")
            if sentence.ru in seen_ru:
                findings.append(f"{mining_set.word}: duplicate trusted Russian sentence")
            if sentence.en in seen_en:
                findings.append(f"{mining_set.word}: duplicate trusted English sentence")
            seen_ru.add(sentence.ru)
            seen_en.add(sentence.en)
        return findings

    @staticmethod
    def validate_sets(sets: list[MiningAuthor.MiningSet], fields_by_note: dict[int, dict[str, str]]) -> list[str]:
        """Run the sentence gate over every set, new and existing."""
        findings: list[str] = []
        for mining_set in sets:
            if mining_set.trusted:
                findings.extend(MiningApply._trusted_findings(mining_set))
                continue
            if mining_set.note_id is None:
                fields = MiningApply.synthetic_fields(mining_set)
                if not mining_set.first_ru.strip():
                    findings.append(f"{mining_set.word}: new note has no first example")
                elif not Mining.contains_lemma(mining_set.first_ru, mining_set.lemma):
                    findings.append(f"{mining_set.word}: first example has no form of the lemma")
                note_id = 0
            else:
                fields = fields_by_note.get(mining_set.note_id)
                if fields is None:
                    findings.append(f"{mining_set.word}: note {mining_set.note_id} not found")
                    continue
                note_id = mining_set.note_id
            sentence_set = Sentences.SentenceSet(
                note_id=note_id,
                word=mining_set.word,
                sentences=mining_set.sentences,
                lemma=mining_set.lemma,
                pos=mining_set.pos or None,
                invariant=mining_set.invariant,
            )
            findings.extend(str(finding) for finding in sentence_set.validate(fields))
        return findings

    @staticmethod
    def _templates() -> tuple[DeckChanges.CardTemplate, ...]:
        """Top-level TTS for all four sentence slots, listening and speaking."""
        return Remedy.sentence_templates(
            (
                (1, "First Exs", "First Tra"),
                (2, "Second Exs", "Second Tra"),
                (3, "Third Exs", "Third Tra"),
                (4, "Fourth Exs", "Fourth Tra"),
            )
        )

    MINING_TEMPLATES = _templates()

    @staticmethod
    def speaking_word_template(client: AnkiConnect) -> DeckChanges.CardTemplate:
        """The speaking word card with TTS instead of the stored ``Audio`` field.

        The listening word card already uses ``{{tts ru_RU:Word}}``.  New notes
        have no stored audio, so the speaking card needs the same top-level TTS.
        """
        existing = client.model_templates("Russian Vocabulary").get("Speak Word")
        if existing is None:
            raise MiningApply.MiningBlockedError(["Speak Word template not found"])
        back = existing["Back"]
        if "{{tts ru_RU:Word}}" not in back:
            back = back.replace("{{Audio}}", "{{tts ru_RU:Word}}")
            if "{{tts ru_RU:Word}}" not in back:
                back += "\n{{tts ru_RU:Word}}"
        return DeckChanges.CardTemplate(name="Speak Word", front=existing["Front"], back=back)

    @staticmethod
    def note_fields(client: AnkiConnect, note_ids: list[int]) -> dict[int, dict[str, str]]:
        ordered = sorted(set(note_ids))
        return {
            int(info["noteId"]): {name: value["value"] for name, value in info["fields"].items()}
            for chunk in Batch.chunks(ordered, MiningApply.INFO_CHUNK)
            for info in client.notes_info(chunk)
        }

    @staticmethod
    def _card_ids(client: AnkiConnect, note_id: int) -> set[int]:
        """The card ids of one note."""
        return {card.id for card in MiningApply._cards_for_notes(client, [note_id]).get(note_id, [])}

    @staticmethod
    def _cards_for_notes(client: AnkiConnect, note_ids: list[int]) -> dict[int, list[Pull.Card]]:
        out: dict[int, list[Pull.Card]] = {}
        ordered = sorted(set(note_ids))
        for chunk in Batch.chunks(ordered, MiningApply.INFO_CHUNK):
            query = " or ".join(f"nid:{note_id}" for note_id in chunk)
            for card_chunk in Batch.chunks(client.find_cards(query), MiningApply.CARD_CHUNK):
                for info in client.cards_info(card_chunk):
                    card = Pull.Card.from_info(info)
                    out.setdefault(card.note_id, []).append(card)
        return out

    @staticmethod
    def _word_surfaces(client: AnkiConnect, deck: str) -> set[str]:
        note_ids = client.find_notes(f'deck:"{deck}"')
        surfaces: set[str] = set()
        for chunk in Batch.chunks(note_ids, MiningApply.INFO_CHUNK):
            for info in client.notes_info(chunk):
                word = info["fields"].get("Word", {}).get("value", "")
                surfaces.add(Mining.normalize_token(word))
        return surfaces

    @staticmethod
    def _route_cards(
        client: AnkiConnect,
        changes: DeckChanges,
        sets_by_note: dict[int, MiningAuthor.MiningSet],
        new_cards: set[int],
        options: MiningApply.RouteOptions,
    ) -> MiningApply.RouteResult:
        """Move new cards to their decks; suspend duplicate mined-sentence cards.

        AnkiConnect creates every card of a newly added note in ``Default`` in
        this collection, so even the word card (ord 0) is moved explicitly.  The
        duplicate mined-sentence cards (ords 2/3) are moved to the slot-1
        sentence deck and then suspended; leaving them in ``Default`` would make
        the deck tree lie about where they live.
        """
        cards_by_note = MiningApply._cards_for_notes(client, list(sets_by_note))
        by_deck: dict[str, list[int]] = {}
        to_suspend: list[int] = []
        for note_id, cards in cards_by_note.items():
            mining_set = sets_by_note[note_id]
            for card in cards:
                if card.id not in new_cards:
                    continue
                if card.ord == 0:
                    if mining_set.note_id is None:
                        by_deck.setdefault(options.words_deck, []).append(card.id)
                    continue
                if card.ord == 1:
                    by_deck.setdefault("_Русский Язык::Говорение::0. Words", []).append(card.id)
                    continue
                if card.ord in MiningApply.DUPLICATE_ORDS:
                    deck = Remedy.sentence_deck(len(mining_set.first_ru), listening=card.ord == 2)
                    by_deck.setdefault(deck, []).append(card.id)
                    if mining_set.note_id is None:
                        to_suspend.append(card.id)
                    continue
                ords = (
                    MiningApply.LISTENING_ORDS if card.ord in MiningApply.LISTENING_ORDS else MiningApply.SPEAKING_ORDS
                )
                slot = ords[card.ord]
                length = int(MiningApply.mining_set_length(mining_set, slot))
                deck = Remedy.sentence_deck(length, listening=card.ord in MiningApply.LISTENING_ORDS)
                by_deck.setdefault(deck, []).append(card.id)
        if not options.dry_run:
            for deck, card_ids in by_deck.items():
                changes.move_cards(card_ids, deck)
            changes.suspend_cards(to_suspend)
        return MiningApply.RouteResult(by_deck=by_deck, to_suspend=to_suspend)

    @staticmethod
    def mining_set_length(mining_set: MiningAuthor.MiningSet, slot: int) -> int:
        if slot == 1:
            return len(mining_set.first_ru)
        for sentence in mining_set.sentences:
            if sentence.slot == slot:
                return len(sentence.ru)
        return 0

    _TAG_RE = re.compile(r"<[^>]+>")
    _SPACE_RE = re.compile(r"\s+")

    @staticmethod
    def normalize_sentence(text: str) -> str:
        """Spelling-only key for comparing an authored sentence with a mined one."""
        text = html.unescape(MiningApply._TAG_RE.sub("", text or ""))
        text = text.lower().replace("ё", "е").replace("\u0301", "")
        return MiningApply._SPACE_RE.sub(" ", text).strip(" .,!?;:")

    @staticmethod
    def _mining_fronts(client: AnkiConnect, deck: str) -> set[str]:
        note_ids = client.find_notes(f'deck:"{deck}"')
        fronts: set[str] = set()
        for chunk in Batch.chunks(note_ids, MiningApply.INFO_CHUNK):
            for info in client.notes_info(chunk):
                if not info:
                    continue
                fronts.add(MiningApply.normalize_sentence(info["fields"].get("Front", {}).get("value", "")))
        return fronts

    @staticmethod
    def _duplicate_collisions(
        client: AnkiConnect,
        fields_by_note: dict[int, dict[str, str]],
        cards_by_note: dict[int, list[Pull.Card]],
        fronts: set[str],
    ) -> MiningApply.Collisions:
        """The new cards whose sentence duplicates a preexisting mined card."""
        collisions: list[MiningApply.Collision] = []
        to_suspend: list[int] = []
        for note_id, fields in fields_by_note.items():
            for slot, ords in MiningApply.SLOT_ORDS.items():
                text = fields.get(f"{MiningApply.SLOT_NAMES[slot - 1]} Exs", "")
                if not text.strip() or MiningApply.normalize_sentence(text) not in fronts:
                    continue
                for card in cards_by_note.get(note_id, []):
                    if card.ord not in ords:
                        continue
                    state = client.are_suspended([card.id])[0]
                    if state is False:
                        to_suspend.append(card.id)
                        collisions.append(
                            MiningApply.Collision(
                                note_id=note_id,
                                word=fields.get("Word", ""),
                                slot=slot,
                                sentence=text,
                                card=card.id,
                            )
                        )
        return MiningApply.Collisions(collisions=collisions, to_suspend=to_suspend)

    @staticmethod
    def suspend_duplicate_sentences(
        client: AnkiConnect,
        manifest_path: Path,
        options: SuspendOptions,
    ) -> MiningApply.DuplicateManifest:
        """Suspend new sentence cards whose text duplicates a preexisting mine card.

        The preexisting Basic card carries the review history; the new
        ``Russian Vocabulary`` sentence card is the duplicate and is the one that
        goes.  First-example duplicates (ords 2/3) were already suspended by the
        apply pass; this catches the contrast slots (ords 4–9) too.
        """
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        note_ids = [
            int(item["note_id"])
            for key in ("created", "updated")
            for item in manifest.get(key, [])
            if item.get("note_id") is not None
        ]
        note_ids = list(dict.fromkeys(note_ids))
        fields_by_note: dict[int, dict[str, str]] = {
            int(info["noteId"]): {name: value["value"] for name, value in info["fields"].items()}
            for chunk in Batch.chunks(note_ids, MiningApply.INFO_CHUNK)
            for info in client.notes_info(chunk)
            if info
        }
        cards_by_note = MiningApply._cards_for_notes(client, note_ids)
        fronts = MiningApply._mining_fronts(client, options.mining_deck)
        collisions, to_suspend = MiningApply._duplicate_collisions(client, fields_by_note, cards_by_note, fronts)
        changes = DeckChanges(client)
        backups: list[Path] = []
        suspended = 0
        if not options.dry_run and to_suspend:
            backups = changes.backup(
                [
                    options.words_deck,
                    f"{MiningApply.LISTENING_ROOT}::1. Short Sentences",
                    f"{MiningApply.LISTENING_ROOT}::2. Medium Sentences",
                    f"{MiningApply.LISTENING_ROOT}::3. Long Sentences",
                    f"{MiningApply.SPEAKING_ROOT}::1. Short Sentences",
                    f"{MiningApply.SPEAKING_ROOT}::2. Medium Sentences",
                    f"{MiningApply.SPEAKING_ROOT}::3. Long Sentences",
                ],
                options.backup_dir,
            )
            suspended = changes.suspend_cards(to_suspend)
        payload = MiningApply.DuplicateManifest(
            applied=datetime.now(UTC).date().isoformat(),
            source_manifest=str(manifest_path),
            duplicates=collisions,
            suspended=suspended if not options.dry_run else len(to_suspend),
            backups=[str(path) for path in backups],
        )
        if not options.dry_run:
            Batch.write_json(options.out_manifest, payload)
        return payload

    @staticmethod
    def _active_ord0(client: AnkiConnect, cards_by_note: dict[int, list[Pull.Card]]) -> MiningApply.ActiveCards:
        """The ord-0 cards and the ids among them that are still active."""
        ord0 = [card for cards in cards_by_note.values() for card in cards if card.ord == 0]
        states = client.are_suspended([card.id for card in ord0]) if ord0 else []
        active = [card.id for card, state in zip(ord0, states, strict=True) if state is False]
        return MiningApply.ActiveCards(ord0=ord0, active=active)

    @staticmethod
    def suspend_amended_words(
        client: AnkiConnect,
        manifest_path: Path,
        options: AmendOptions,
    ) -> MiningApply.AmendManifest:
        """Suspend the listening word cards of the notes a mining batch touched.

        The Phase 6 policy is that once a weak word has sentences, its listening
        word card is suspended and the speaking word card stays.  ``include_created``
        applies the same rule to the new GAP notes; without it only the notes in
        the manifest's ``updated`` list are suspended.
        """
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        note_ids = [int(item["note_id"]) for item in manifest.get("updated", [])]
        if options.include_created:
            note_ids.extend(int(item["note_id"]) for item in manifest.get("created", []))
        cards_by_note = MiningApply._cards_for_notes(client, note_ids)
        ord0, active = MiningApply._active_ord0(client, cards_by_note)
        changes = DeckChanges(client)
        backups: list[Path] = []
        suspended = 0
        if not options.dry_run and active:
            backups = changes.backup([options.words_deck], options.backup_dir)
            suspended = changes.suspend_cards(active)
        payload = MiningApply.AmendManifest(
            applied=datetime.now(UTC).date().isoformat(),
            source_manifest=str(manifest_path),
            notes=len(note_ids),
            ord0_cards=len(ord0),
            already_suspended=len(ord0) - len(active),
            suspended=suspended if not options.dry_run else len(active),
            backups=[str(path) for path in backups],
        )
        if not options.dry_run:
            Batch.write_json(options.out_manifest, payload)
        return payload

    @staticmethod
    def _matches(by_word: Any, word: str, missing: list[str]) -> list[int]:
        """The notes that spell ``word``; record a miss so the report can name it."""
        matches = by_word.get(Mining.normalize_token(word), [])
        if not matches:
            missing.append(word)
        return matches

    @staticmethod
    def _apply_word_fixes(changes: DeckChanges, fixes: Any, dry_run: bool) -> list[MiningApply.WordFix]:
        updated: list[MiningApply.WordFix] = []
        for raw_note_id, new_word in fixes.get("words", {}).items():
            note_id = int(raw_note_id)
            if not dry_run:
                changes.update_fields(note_id, {"Word": str(new_word)})
            updated.append(MiningApply.WordFix(note_id=note_id, word=str(new_word)))
        return updated

    @staticmethod
    def _apply_sentence_fixes(changes: DeckChanges, fixes: Any, dry_run: bool) -> list[MiningApply.SentenceFix]:
        updated: list[MiningApply.SentenceFix] = []
        for raw_note_id, raw_fields in fixes.get("sentences", {}).items():
            note_id = int(raw_note_id)
            patch = {str(name): str(value) for name, value in raw_fields.items()}
            if not dry_run:
                changes.update_fields(note_id, patch)
            updated.append(MiningApply.SentenceFix(note_id=note_id, fields=patch))
        return updated

    @staticmethod
    def _apply_meaning_fixes(
        changes: DeckChanges,
        by_word: Any,
        fixes: Any,
        missing: list[str],
        dry_run: bool,
    ) -> list[MiningApply.MeaningFix]:
        updated: list[MiningApply.MeaningFix] = []
        for word, gloss in fixes.get("meanings", {}).items():
            matches = MiningApply._matches(by_word, word, missing)
            if not matches:
                continue
            if not dry_run:
                for note_id in matches:
                    changes.update_fields(note_id, {"Meaning": str(gloss)})
            updated.append(MiningApply.MeaningFix(word=word, meaning=str(gloss), notes=matches))
        return updated

    @staticmethod
    def _apply_delete_fixes(
        changes: DeckChanges,
        by_word: Any,
        fixes: Any,
        missing: list[str],
        dry_run: bool,
    ) -> list[MiningApply.DeleteFix]:
        deleted: list[MiningApply.DeleteFix] = []
        for word in fixes.get("delete", []):
            matches = MiningApply._matches(by_word, word, missing)
            if not matches:
                continue
            if len(matches) > 1:
                missing.append(f"{word} (ambiguous: {matches})")
                continue
            if not dry_run:
                changes.delete_notes(matches)
            deleted.append(MiningApply.DeleteFix(word=word, notes=matches))
        return deleted

    @staticmethod
    def apply_mining_fixes(
        client: AnkiConnect,
        fixes_path: Path,
        *,
        dry_run: bool,
        manifest_path: Path,
        words_deck: str = "_Русский Язык::Аудирование (Слова)",
    ) -> MiningApply.FixesManifest:
        """Fill missing glosses and delete non-words created by the mining pass.

        ``fixes.json`` has ``{"meanings": {word: gloss}, "delete": [word, ...]}``.
        Words are matched stress-insensitively against the vocabulary deck; a
        deletion is refused when it would remove more than one note, so a typo
        cannot take a real word with it.
        """
        fixes = json.loads(fixes_path.read_text(encoding="utf-8"))
        note_ids = client.find_notes(f'deck:"{words_deck}"')
        by_word: dict[str, list[int]] = {}
        for chunk in Batch.chunks(note_ids, MiningApply.INFO_CHUNK):
            for info in client.notes_info(chunk):
                word = info["fields"].get("Word", {}).get("value", "")
                by_word.setdefault(Mining.normalize_token(word), []).append(int(info["noteId"]))

        changes = DeckChanges(client)
        updated_words = MiningApply._apply_word_fixes(changes, fixes, dry_run)
        updated_sentences = MiningApply._apply_sentence_fixes(changes, fixes, dry_run)
        missing: list[str] = []
        updated = MiningApply._apply_meaning_fixes(changes, by_word, fixes, missing, dry_run)
        deleted = MiningApply._apply_delete_fixes(changes, by_word, fixes, missing, dry_run)

        manifest = MiningApply.FixesManifest(
            applied=datetime.now(UTC).date().isoformat(),
            fixes=str(fixes_path),
            updated=updated,
            updated_words=updated_words,
            updated_sentences=updated_sentences,
            deleted=deleted,
            missing=missing,
        )
        if not dry_run:
            Batch.write_json(manifest_path, manifest)
        return manifest

    @staticmethod
    def apply_mining_templates(
        client: AnkiConnect,
        *,
        dry_run: bool,
        manifest_path: Path,
        model: str = "Russian Vocabulary",
    ) -> tuple[str, ...]:
        """Update the eight sentence templates and the speaking word TTS."""
        templates = (*MiningApply.MINING_TEMPLATES, MiningApply.speaking_word_template(client))
        changes = DeckChanges(client)
        written: list[str] = []
        for template in templates:
            if dry_run:
                if DeckChanges.template_differs(client, model, template):
                    written.append(template.name)
            elif changes.add_template(model, template):
                written.append(template.name)
        if not dry_run:
            Batch.write_json(
                manifest_path,
                MiningApply.TemplateManifest(
                    applied=datetime.now(UTC).date().isoformat(),
                    model=model,
                    templates_written=list(written),
                ),
            )
        return tuple(written)

    @dataclass(frozen=True)
    class MiningPlan:
        """The validated batch plan: what exists, what is new, what is missing."""

        weak: list[MiningAuthor.MiningSet]
        created_sets: list[MiningAuthor.MiningSet]
        skipped_existing: tuple[str, ...]
        templates: tuple[DeckChanges.CardTemplate, ...]
        missing_templates: tuple[str, ...]
        fields_by_note: dict[int, dict[str, str]]

    @staticmethod
    def _plan(
        client: AnkiConnect, sets: list[MiningAuthor.MiningSet], options: MiningApplyOptions
    ) -> MiningApply.MiningPlan:
        weak = [item for item in sets if item.note_id is not None]
        gap = [item for item in sets if item.note_id is None]
        fields_by_note = MiningApply.note_fields(client, [item.note_id for item in weak if item.note_id is not None])
        findings = MiningApply.validate_sets(sets, fields_by_note)
        if findings:
            raise MiningApply.MiningBlockedError(findings)
        existing = MiningApply._word_surfaces(client, options.words_deck)
        created_sets = [item for item in gap if Mining.normalize_token(item.word) not in existing]
        skipped_existing = tuple(item.lemma for item in gap if Mining.normalize_token(item.word) in existing)
        templates = (*MiningApply.MINING_TEMPLATES, MiningApply.speaking_word_template(client))
        missing_templates = tuple(
            template.name for template in templates if DeckChanges.template_differs(client, options.model, template)
        )
        return MiningApply.MiningPlan(
            weak=weak,
            created_sets=created_sets,
            skipped_existing=skipped_existing,
            templates=templates,
            missing_templates=missing_templates,
            fields_by_note=fields_by_note,
        )

    @staticmethod
    def _dry_run_report(plan: MiningApply.MiningPlan) -> MiningApply.MiningApplyReport:
        return MiningApply.MiningApplyReport(
            dry_run=True,
            created=len(plan.created_sets),
            updated=len(plan.weak),
            cards_moved={},
            cards_suspended=len(plan.created_sets) * 2,
            templates_written=plan.missing_templates,
            skipped_existing=plan.skipped_existing,
            manifest=None,
        )

    @staticmethod
    def _deck_names(options: MiningApplyOptions) -> list[str]:
        return [
            options.words_deck,
            options.speaking_words_deck,
            f"{MiningApply.LISTENING_ROOT}::1. Short Sentences",
            f"{MiningApply.LISTENING_ROOT}::2. Medium Sentences",
            f"{MiningApply.LISTENING_ROOT}::3. Long Sentences",
            f"{MiningApply.SPEAKING_ROOT}::1. Short Sentences",
            f"{MiningApply.SPEAKING_ROOT}::2. Medium Sentences",
            f"{MiningApply.SPEAKING_ROOT}::3. Long Sentences",
        ]

    @staticmethod
    def _create_notes(
        changes: DeckChanges,
        plan: MiningApply.MiningPlan,
        options: MiningApplyOptions,
    ) -> list[MiningApply.CreatedNote]:
        created: list[MiningApply.CreatedNote] = []
        for chunk in Batch.chunks(plan.created_sets, MiningApply.NOTE_CHUNK):
            payloads = [
                DeckChanges.NotePayload(
                    deck=options.words_deck,
                    model=options.model,
                    fields=MiningApply.new_note_fields(item),
                )
                for item in chunk
            ]
            ids = changes.add_notes(payloads)
            created.extend(
                MiningApply.CreatedNote(mining_set=item, note_id=note_id)
                for item, note_id in zip(chunk, ids, strict=True)
            )
        return created

    @staticmethod
    def _update_weak(changes: DeckChanges, plan: MiningApply.MiningPlan) -> list[MiningApply.UpdatedNote]:
        updated: list[MiningApply.UpdatedNote] = []
        for item in plan.weak:
            if item.note_id is None:
                continue
            patch = MiningApply.patch_fields(item)
            changes.update_fields(item.note_id, patch)
            updated.append(MiningApply.UpdatedNote(mining_set=item, patch=patch))
        return updated

    @staticmethod
    def _card_ids_for(client: AnkiConnect, note_id: int) -> set[int]:
        return {card.id for card in MiningApply._cards_for_notes(client, [note_id]).get(note_id, [])}

    @staticmethod
    def _new_cards(
        client: AnkiConnect,
        created_notes: list[MiningApply.CreatedNote],
        weak: list[MiningAuthor.MiningSet],
        before_cards: dict[int, set[int]],
    ) -> set[int]:
        new_cards = {
            card.id
            for note in created_notes
            for card in MiningApply._cards_for_notes(client, [note.note_id]).get(note.note_id, [])
        }
        for item in weak:
            if item.note_id is None:
                continue
            after = MiningApply._card_ids_for(client, item.note_id)
            new_cards.update(after - before_cards.get(item.note_id, set()))
        return new_cards

    @dataclass(frozen=True)
    class BatchManifestInput:
        """The write outcomes the manifest records."""

        backups: list[Path]
        templates_written: tuple[str, ...]
        created_notes: list[MiningApply.CreatedNote]
        updated: list[MiningApply.UpdatedNote]
        cards_moved: dict[str, list[int]]
        suspended: list[int]
        new_cards: set[int]

    @staticmethod
    def _batch_manifest(
        client: AnkiConnect,
        plan: MiningApply.MiningPlan,
        options: MiningApplyOptions,
        inputs: MiningApply.BatchManifestInput,
    ) -> MiningApply.BatchManifest:
        manifest_notes = [
            MiningApply.CreatedRecord(
                note_id=note.note_id,
                lemma=note.mining_set.lemma,
                word=note.mining_set.word,
                classification=note.mining_set.classification,
                fields=MiningApply.new_note_fields(note.mining_set),
                cards=[card.id for card in MiningApply._cards_for_notes(client, [note.note_id]).get(note.note_id, [])],
            )
            for note in inputs.created_notes
        ]
        manifest_updates = [
            MiningApply.UpdatedRecord(
                note_id=note.mining_set.note_id,
                lemma=note.mining_set.lemma,
                fields=note.patch,
                new_cards=[
                    card.id
                    for card in MiningApply._cards_for_notes(client, [note.mining_set.note_id]).get(
                        note.mining_set.note_id, []
                    )
                    if card.id in inputs.new_cards
                ],
            )
            for note in inputs.updated
            if note.mining_set.note_id is not None
        ]
        return MiningApply.BatchManifest(
            applied=datetime.now(UTC).date().isoformat(),
            model=options.model,
            backups=[str(path) for path in inputs.backups],
            templates_written=list(inputs.templates_written),
            created=manifest_notes,
            updated=manifest_updates,
            moved={deck: len(ids) for deck, ids in inputs.cards_moved.items()},
            suspended=inputs.suspended,
            skipped_existing=list(plan.skipped_existing),
        )

    @staticmethod
    def _write_batch(
        client: AnkiConnect, plan: MiningApply.MiningPlan, options: MiningApplyOptions
    ) -> MiningApply.MiningApplyReport:
        changes = DeckChanges(client)
        decks = MiningApply._deck_names(options)
        backups = changes.backup(decks, options.backup_dir)
        changes.ensure_decks(decks)
        templates_written = tuple(
            template.name for template in plan.templates if changes.add_template(options.model, template)
        )
        before_cards = {
            item.note_id: MiningApply._card_ids(client, item.note_id) for item in plan.weak if item.note_id is not None
        }
        created_notes = MiningApply._create_notes(changes, plan, options)
        updated = MiningApply._update_weak(changes, plan)
        sets_by_note: dict[int, MiningAuthor.MiningSet] = {note.note_id: note.mining_set for note in created_notes}
        sets_by_note.update({item.note_id: item for item in plan.weak if item.note_id is not None})
        new_cards = MiningApply._new_cards(client, created_notes, plan.weak, before_cards)
        cards_moved, suspended = MiningApply._route_cards(
            client,
            changes,
            sets_by_note,
            new_cards,
            MiningApply.RouteOptions(dry_run=False, words_deck=options.words_deck),
        )
        manifest = MiningApply._batch_manifest(
            client,
            plan,
            options,
            MiningApply.BatchManifestInput(
                backups=backups,
                templates_written=templates_written,
                created_notes=created_notes,
                updated=updated,
                cards_moved=cards_moved,
                suspended=suspended,
                new_cards=new_cards,
            ),
        )
        Batch.write_json(options.manifest_path, manifest)
        if len(created_notes) != len(plan.created_sets):
            raise MiningApply.MiningVerificationError(
                f"expected {len(plan.created_sets)} new notes, Anki created {len(created_notes)}",
                options.manifest_path,
            )
        return MiningApply.MiningApplyReport(
            dry_run=False,
            created=len(created_notes),
            updated=len(updated),
            cards_moved={deck: len(ids) for deck, ids in cards_moved.items()},
            cards_suspended=len(suspended),
            templates_written=templates_written,
            skipped_existing=plan.skipped_existing,
            manifest=options.manifest_path,
        )

    @staticmethod
    def apply_mining_sets(
        client: AnkiConnect,
        sets: list[MiningAuthor.MiningSet],
        options: MiningApplyOptions,
    ) -> MiningApply.MiningApplyReport:
        """Validate, then write the batch (or describe exactly what would change)."""
        plan = MiningApply._plan(client, sets, options)
        if options.dry_run:
            return MiningApply._dry_run_report(plan)
        return MiningApply._write_batch(client, plan, options)
