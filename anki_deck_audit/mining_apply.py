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
from typing import Any, NamedTuple

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.batch import Batch
from anki_deck_audit.deck_changes import DeckChanges
from anki_deck_audit.mining import contains_lemma, normalize_token
from anki_deck_audit.mining_author import MiningSet
from anki_deck_audit.pull import Pull
from anki_deck_audit.remedy import sentence_deck, sentence_templates
from anki_deck_audit.sentences import (
    MAX_CHARS,
    MAX_WORDS,
    SentenceSet,
    validate,
)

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
    words_deck: str = WORDS_DECK


@dataclass(frozen=True)
class SuspendOptions:
    """Inputs for a duplicate-suspension pass."""

    dry_run: bool
    backup_dir: Path
    out_manifest: Path
    words_deck: str = WORDS_DECK
    mining_deck: str = MINING_DECK


@dataclass(frozen=True)
class AmendOptions:
    """Inputs for suspending the word cards a batch amended."""

    dry_run: bool
    backup_dir: Path
    out_manifest: Path
    words_deck: str = WORDS_DECK
    include_created: bool = False


@dataclass(frozen=True)
class MiningApplyOptions:
    """Everything a mining batch write needs besides the sets."""

    dry_run: bool
    backup_dir: Path
    manifest_path: Path
    model: str = MODEL
    words_deck: str = WORDS_DECK
    speaking_words_deck: str = SPEAKING_WORDS_DECK


def load_mining_sets(dir_path: Path) -> list[MiningSet]:
    """Every set in every ``*.json`` under ``dir_path``, sorted by filename."""
    return Batch.load_sets(dir_path, MiningSet.from_payload, skip=lambda item: "lemma" not in item)


class SlotFields(NamedTuple):
    """The three model fields one sentence slot owns."""

    exs: str
    tra: str
    length: str


def _slot_fields(slot: int) -> SlotFields:
    name = SLOT_NAMES[slot - 1]
    return SlotFields(exs=f"{name} Exs", tra=f"{name} Tra", length=f"Length {slot}")


def new_note_fields(mining_set: MiningSet) -> dict[str, str]:
    """All fields for a new vocabulary note, with lengths for every slot."""
    fields = {
        # Frequency is the model's first field; Anki refuses a note whose
        # first field is empty.  "0" means "not ranked" — the deck's other
        # values are corpus ranks, which we do not have for a mined word.
        "Frequency": "0",
        "Word": mining_set.word,
        "Meaning": mining_set.meaning,
        "Tag": mining_set.tag,
        "First Exs": mining_set.first_ru,
        "First Tra": mining_set.first_en,
        "Length 1": str(len(mining_set.first_ru)),
        "Second Exs": "",
        "Second Tra": "",
        "Length 2": "0",
        "Third Exs": "",
        "Third Tra": "",
        "Length 3": "0",
        "Fourth Exs": "",
        "Fourth Tra": "",
        "Length 4": "0",
    }
    for sentence in mining_set.sentences:
        exs, tra, length = _slot_fields(sentence.slot)
        fields[exs] = sentence.ru
        fields[tra] = sentence.en
        fields[length] = str(len(sentence.ru))
    return fields


def patch_fields(mining_set: MiningSet) -> dict[str, str]:
    """The field patch for an existing weak note — only the filled slots."""
    fields: dict[str, str] = {}
    for sentence in mining_set.sentences:
        exs, tra, length = _slot_fields(sentence.slot)
        fields[exs] = sentence.ru
        fields[tra] = sentence.en
        fields[length] = str(len(sentence.ru))
    return fields


def synthetic_fields(mining_set: MiningSet) -> dict[str, str]:
    return new_note_fields(mining_set)


_CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")


def _trusted_findings(mining_set: MiningSet) -> list[str]:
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
        if len(sentence.ru) > MAX_CHARS or len(sentence.ru.split()) > MAX_WORDS:
            findings.append(f"{mining_set.word}: trusted sentence too long")
        if _CYRILLIC_RE.search(sentence.en):
            findings.append(f"{mining_set.word}: trusted English side has Cyrillic")
        if sentence.ru in seen_ru:
            findings.append(f"{mining_set.word}: duplicate trusted Russian sentence")
        if sentence.en in seen_en:
            findings.append(f"{mining_set.word}: duplicate trusted English sentence")
        seen_ru.add(sentence.ru)
        seen_en.add(sentence.en)
    return findings


def validate_sets(sets: list[MiningSet], fields_by_note: dict[int, dict[str, str]]) -> list[str]:
    """Run the sentence gate over every set, new and existing."""
    findings: list[str] = []
    for mining_set in sets:
        if mining_set.trusted:
            findings.extend(_trusted_findings(mining_set))
            continue
        if mining_set.note_id is None:
            fields = synthetic_fields(mining_set)
            if not mining_set.first_ru.strip():
                findings.append(f"{mining_set.word}: new note has no first example")
            elif not contains_lemma(mining_set.first_ru, mining_set.lemma):
                findings.append(f"{mining_set.word}: first example has no form of the lemma")
            note_id = 0
        else:
            fields = fields_by_note.get(mining_set.note_id)
            if fields is None:
                findings.append(f"{mining_set.word}: note {mining_set.note_id} not found")
                continue
            note_id = mining_set.note_id
        sentence_set = SentenceSet(
            note_id=note_id,
            word=mining_set.word,
            sentences=mining_set.sentences,
            lemma=mining_set.lemma,
            pos=mining_set.pos or None,
            invariant=mining_set.invariant,
        )
        findings.extend(str(finding) for finding in validate(sentence_set, fields))
    return findings


def _templates() -> tuple[DeckChanges.CardTemplate, ...]:
    """Top-level TTS for all four sentence slots, listening and speaking."""
    return sentence_templates(
        (
            (1, "First Exs", "First Tra"),
            (2, "Second Exs", "Second Tra"),
            (3, "Third Exs", "Third Tra"),
            (4, "Fourth Exs", "Fourth Tra"),
        )
    )


MINING_TEMPLATES = _templates()


def speaking_word_template(client: AnkiConnect) -> DeckChanges.CardTemplate:
    """The speaking word card with TTS instead of the stored ``Audio`` field.

    The listening word card already uses ``{{tts ru_RU:Word}}``.  New notes
    have no stored audio, so the speaking card needs the same top-level TTS.
    """
    existing = client.model_templates(MODEL).get("Speak Word")
    if existing is None:
        raise MiningBlockedError(["Speak Word template not found"])
    back = existing["Back"]
    if "{{tts ru_RU:Word}}" not in back:
        back = back.replace("{{Audio}}", "{{tts ru_RU:Word}}")
        if "{{tts ru_RU:Word}}" not in back:
            back += "\n{{tts ru_RU:Word}}"
    return DeckChanges.CardTemplate(name="Speak Word", front=existing["Front"], back=back)


def note_fields(client: AnkiConnect, note_ids: list[int]) -> dict[int, dict[str, str]]:
    ordered = sorted(set(note_ids))
    return {
        int(info["noteId"]): {name: value["value"] for name, value in info["fields"].items()}
        for chunk in Batch.chunks(ordered, INFO_CHUNK)
        for info in client.notes_info(chunk)
    }


def _card_ids(client: AnkiConnect, note_id: int) -> set[int]:
    """The card ids of one note."""
    return {card.id for card in _cards_for_notes(client, [note_id]).get(note_id, [])}


def _cards_for_notes(client: AnkiConnect, note_ids: list[int]) -> dict[int, list[Pull.Card]]:
    out: dict[int, list[Pull.Card]] = {}
    ordered = sorted(set(note_ids))
    for chunk in Batch.chunks(ordered, INFO_CHUNK):
        query = " or ".join(f"nid:{note_id}" for note_id in chunk)
        for card_chunk in Batch.chunks(client.find_cards(query), CARD_CHUNK):
            for info in client.cards_info(card_chunk):
                card = Pull.Card.from_info(info)
                out.setdefault(card.note_id, []).append(card)
    return out


def _word_surfaces(client: AnkiConnect, deck: str) -> set[str]:
    note_ids = client.find_notes(f'deck:"{deck}"')
    surfaces: set[str] = set()
    for chunk in Batch.chunks(note_ids, INFO_CHUNK):
        for info in client.notes_info(chunk):
            word = info["fields"].get("Word", {}).get("value", "")
            surfaces.add(normalize_token(word))
    return surfaces


def _route_cards(
    client: AnkiConnect,
    changes: DeckChanges,
    sets_by_note: dict[int, MiningSet],
    new_cards: set[int],
    options: RouteOptions,
) -> tuple[dict[str, list[int]], list[int]]:
    """Move new cards to their decks; suspend duplicate mined-sentence cards.

    AnkiConnect creates every card of a newly added note in ``Default`` in
    this collection, so even the word card (ord 0) is moved explicitly.  The
    duplicate mined-sentence cards (ords 2/3) are moved to the slot-1
    sentence deck and then suspended; leaving them in ``Default`` would make
    the deck tree lie about where they live.
    """
    cards_by_note = _cards_for_notes(client, list(sets_by_note))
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
                by_deck.setdefault(SPEAKING_WORDS_DECK, []).append(card.id)
                continue
            if card.ord in DUPLICATE_ORDS:
                deck = sentence_deck(len(mining_set.first_ru), listening=card.ord == 2)
                by_deck.setdefault(deck, []).append(card.id)
                if mining_set.note_id is None:
                    to_suspend.append(card.id)
                continue
            ords = LISTENING_ORDS if card.ord in LISTENING_ORDS else SPEAKING_ORDS
            slot = ords[card.ord]
            length = int(mining_set_length(mining_set, slot))
            deck = sentence_deck(length, listening=card.ord in LISTENING_ORDS)
            by_deck.setdefault(deck, []).append(card.id)
    if not options.dry_run:
        for deck, card_ids in by_deck.items():
            changes.move_cards(card_ids, deck)
        changes.suspend_cards(to_suspend)
    return by_deck, to_suspend


def mining_set_length(mining_set: MiningSet, slot: int) -> int:
    if slot == 1:
        return len(mining_set.first_ru)
    for sentence in mining_set.sentences:
        if sentence.slot == slot:
            return len(sentence.ru)
    return 0


_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")


def normalize_sentence(text: str) -> str:
    """Spelling-only key for comparing an authored sentence with a mined one."""
    text = html.unescape(_TAG_RE.sub("", text or ""))
    text = text.lower().replace("ё", "е").replace("\u0301", "")
    return _SPACE_RE.sub(" ", text).strip(" .,!?;:")


def _mining_fronts(client: AnkiConnect, deck: str) -> set[str]:
    note_ids = client.find_notes(f'deck:"{deck}"')
    fronts: set[str] = set()
    for chunk in Batch.chunks(note_ids, INFO_CHUNK):
        for info in client.notes_info(chunk):
            if not info:
                continue
            fronts.add(normalize_sentence(info["fields"].get("Front", {}).get("value", "")))
    return fronts


def _duplicate_collisions(
    client: AnkiConnect,
    fields_by_note: dict[int, dict[str, str]],
    cards_by_note: dict[int, list[Pull.Card]],
    fronts: set[str],
) -> tuple[list[dict[str, Any]], list[int]]:
    """The new cards whose sentence duplicates a preexisting mined card."""
    collisions: list[dict[str, Any]] = []
    to_suspend: list[int] = []
    for note_id, fields in fields_by_note.items():
        for slot, ords in SLOT_ORDS.items():
            text = fields.get(f"{SLOT_NAMES[slot - 1]} Exs", "")
            if not text.strip() or normalize_sentence(text) not in fronts:
                continue
            for card in cards_by_note.get(note_id, []):
                if card.ord not in ords:
                    continue
                state = client.are_suspended([card.id])[0]
                if state is False:
                    to_suspend.append(card.id)
                    collisions.append(
                        {
                            "note_id": note_id,
                            "word": fields.get("Word", ""),
                            "slot": slot,
                            "sentence": text,
                            "card": card.id,
                        }
                    )
    return collisions, to_suspend


def suspend_duplicate_sentences(
    client: AnkiConnect,
    manifest_path: Path,
    options: SuspendOptions,
) -> dict[str, Any]:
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
        for chunk in Batch.chunks(note_ids, INFO_CHUNK)
        for info in client.notes_info(chunk)
        if info
    }
    cards_by_note = _cards_for_notes(client, note_ids)
    fronts = _mining_fronts(client, options.mining_deck)
    collisions, to_suspend = _duplicate_collisions(client, fields_by_note, cards_by_note, fronts)
    changes = DeckChanges(client)
    backups: list[Path] = []
    suspended = 0
    if not options.dry_run and to_suspend:
        backups = changes.backup(
            [
                options.words_deck,
                f"{LISTENING_ROOT}::1. Short Sentences",
                f"{LISTENING_ROOT}::2. Medium Sentences",
                f"{LISTENING_ROOT}::3. Long Sentences",
                f"{SPEAKING_ROOT}::1. Short Sentences",
                f"{SPEAKING_ROOT}::2. Medium Sentences",
                f"{SPEAKING_ROOT}::3. Long Sentences",
            ],
            options.backup_dir,
        )
        suspended = changes.suspend_cards(to_suspend)
    payload = {
        "applied": datetime.now(UTC).date().isoformat(),
        "source_manifest": str(manifest_path),
        "duplicates": collisions,
        "suspended": suspended if not options.dry_run else len(to_suspend),
        "backups": [str(path) for path in backups],
    }
    if not options.dry_run:
        Batch.write_json(options.out_manifest, payload)
    return payload


def _active_ord0(client: AnkiConnect, cards_by_note: dict[int, list[Pull.Card]]) -> tuple[list[Pull.Card], list[int]]:
    """The ord-0 cards and the ids among them that are still active."""
    ord0 = [card for cards in cards_by_note.values() for card in cards if card.ord == 0]
    states = client.are_suspended([card.id for card in ord0]) if ord0 else []
    active = [card.id for card, state in zip(ord0, states, strict=True) if state is False]
    return ord0, active


def suspend_amended_words(
    client: AnkiConnect,
    manifest_path: Path,
    options: AmendOptions,
) -> dict[str, Any]:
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
    cards_by_note = _cards_for_notes(client, note_ids)
    ord0, active = _active_ord0(client, cards_by_note)
    changes = DeckChanges(client)
    backups: list[Path] = []
    suspended = 0
    if not options.dry_run and active:
        backups = changes.backup([options.words_deck], options.backup_dir)
        suspended = changes.suspend_cards(active)
    payload = {
        "applied": datetime.now(UTC).date().isoformat(),
        "source_manifest": str(manifest_path),
        "notes": len(note_ids),
        "ord0_cards": len(ord0),
        "already_suspended": len(ord0) - len(active),
        "suspended": suspended if not options.dry_run else len(active),
        "backups": [str(path) for path in backups],
    }
    if not options.dry_run:
        Batch.write_json(options.out_manifest, payload)
    return payload


def _matches(by_word: dict[str, list[int]], word: str, missing: list[str]) -> list[int]:
    """The notes that spell ``word``; record a miss so the report can name it."""
    matches = by_word.get(normalize_token(word), [])
    if not matches:
        missing.append(word)
    return matches


def _apply_word_fixes(changes: DeckChanges, fixes: dict[str, Any], dry_run: bool) -> list[dict[str, Any]]:
    updated: list[dict[str, Any]] = []
    for raw_note_id, new_word in fixes.get("words", {}).items():
        note_id = int(raw_note_id)
        if not dry_run:
            changes.update_fields(note_id, {"Word": str(new_word)})
        updated.append({"note_id": note_id, "word": str(new_word)})
    return updated


def _apply_sentence_fixes(changes: DeckChanges, fixes: dict[str, Any], dry_run: bool) -> list[dict[str, Any]]:
    updated: list[dict[str, Any]] = []
    for raw_note_id, raw_fields in fixes.get("sentences", {}).items():
        note_id = int(raw_note_id)
        patch = {str(name): str(value) for name, value in raw_fields.items()}
        if not dry_run:
            changes.update_fields(note_id, patch)
        updated.append({"note_id": note_id, "fields": patch})
    return updated


def _apply_meaning_fixes(
    changes: DeckChanges,
    by_word: dict[str, list[int]],
    fixes: dict[str, Any],
    missing: list[str],
    dry_run: bool,
) -> list[dict[str, Any]]:
    updated: list[dict[str, Any]] = []
    for word, gloss in fixes.get("meanings", {}).items():
        matches = _matches(by_word, word, missing)
        if not matches:
            continue
        if not dry_run:
            for note_id in matches:
                changes.update_fields(note_id, {"Meaning": str(gloss)})
        updated.append({"word": word, "meaning": str(gloss), "notes": matches})
    return updated


def _apply_delete_fixes(
    changes: DeckChanges,
    by_word: dict[str, list[int]],
    fixes: dict[str, Any],
    missing: list[str],
    dry_run: bool,
) -> list[dict[str, Any]]:
    deleted: list[dict[str, Any]] = []
    for word in fixes.get("delete", []):
        matches = _matches(by_word, word, missing)
        if not matches:
            continue
        if len(matches) > 1:
            missing.append(f"{word} (ambiguous: {matches})")
            continue
        if not dry_run:
            changes.delete_notes(matches)
        deleted.append({"word": word, "notes": matches})
    return deleted


def apply_mining_fixes(
    client: AnkiConnect,
    fixes_path: Path,
    *,
    dry_run: bool,
    manifest_path: Path,
    words_deck: str = WORDS_DECK,
) -> dict[str, Any]:
    """Fill missing glosses and delete non-words created by the mining pass.

    ``fixes.json`` has ``{"meanings": {word: gloss}, "delete": [word, ...]}``.
    Words are matched stress-insensitively against the vocabulary deck; a
    deletion is refused when it would remove more than one note, so a typo
    cannot take a real word with it.
    """
    fixes = json.loads(fixes_path.read_text(encoding="utf-8"))
    note_ids = client.find_notes(f'deck:"{words_deck}"')
    by_word: dict[str, list[int]] = {}
    for chunk in Batch.chunks(note_ids, INFO_CHUNK):
        for info in client.notes_info(chunk):
            word = info["fields"].get("Word", {}).get("value", "")
            by_word.setdefault(normalize_token(word), []).append(int(info["noteId"]))

    changes = DeckChanges(client)
    updated_words = _apply_word_fixes(changes, fixes, dry_run)
    updated_sentences = _apply_sentence_fixes(changes, fixes, dry_run)
    missing: list[str] = []
    updated = _apply_meaning_fixes(changes, by_word, fixes, missing, dry_run)
    deleted = _apply_delete_fixes(changes, by_word, fixes, missing, dry_run)

    manifest = {
        "applied": datetime.now(UTC).date().isoformat(),
        "fixes": str(fixes_path),
        "updated": updated,
        "updated_words": updated_words,
        "updated_sentences": updated_sentences,
        "deleted": deleted,
        "missing": missing,
    }
    if not dry_run:
        Batch.write_json(manifest_path, manifest)
    return manifest


def apply_mining_templates(
    client: AnkiConnect,
    *,
    dry_run: bool,
    manifest_path: Path,
    model: str = MODEL,
) -> tuple[str, ...]:
    """Update the eight sentence templates and the speaking word TTS."""
    templates = (*MINING_TEMPLATES, speaking_word_template(client))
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
            {
                "applied": datetime.now(UTC).date().isoformat(),
                "model": model,
                "templates_written": list(written),
            },
        )
    return tuple(written)


@dataclass(frozen=True)
class MiningPlan:
    """The validated batch plan: what exists, what is new, what is missing."""

    weak: list[MiningSet]
    created_sets: list[MiningSet]
    skipped_existing: tuple[str, ...]
    templates: tuple[DeckChanges.CardTemplate, ...]
    missing_templates: tuple[str, ...]
    fields_by_note: dict[int, dict[str, str]]


def _plan(client: AnkiConnect, sets: list[MiningSet], options: MiningApplyOptions) -> MiningPlan:
    weak = [item for item in sets if item.note_id is not None]
    gap = [item for item in sets if item.note_id is None]
    fields_by_note = note_fields(client, [item.note_id for item in weak if item.note_id is not None])
    findings = validate_sets(sets, fields_by_note)
    if findings:
        raise MiningBlockedError(findings)
    existing = _word_surfaces(client, options.words_deck)
    created_sets = [item for item in gap if normalize_token(item.word) not in existing]
    skipped_existing = tuple(item.lemma for item in gap if normalize_token(item.word) in existing)
    templates = (*MINING_TEMPLATES, speaking_word_template(client))
    missing_templates = tuple(
        template.name for template in templates if DeckChanges.template_differs(client, options.model, template)
    )
    return MiningPlan(
        weak=weak,
        created_sets=created_sets,
        skipped_existing=skipped_existing,
        templates=templates,
        missing_templates=missing_templates,
        fields_by_note=fields_by_note,
    )


def _dry_run_report(plan: MiningPlan) -> MiningApplyReport:
    return MiningApplyReport(
        dry_run=True,
        created=len(plan.created_sets),
        updated=len(plan.weak),
        cards_moved={},
        cards_suspended=len(plan.created_sets) * 2,
        templates_written=plan.missing_templates,
        skipped_existing=plan.skipped_existing,
        manifest=None,
    )


def _deck_names(options: MiningApplyOptions) -> list[str]:
    return [
        options.words_deck,
        options.speaking_words_deck,
        f"{LISTENING_ROOT}::1. Short Sentences",
        f"{LISTENING_ROOT}::2. Medium Sentences",
        f"{LISTENING_ROOT}::3. Long Sentences",
        f"{SPEAKING_ROOT}::1. Short Sentences",
        f"{SPEAKING_ROOT}::2. Medium Sentences",
        f"{SPEAKING_ROOT}::3. Long Sentences",
    ]


def _create_notes(
    changes: DeckChanges,
    plan: MiningPlan,
    options: MiningApplyOptions,
) -> list[tuple[MiningSet, int]]:
    created: list[tuple[MiningSet, int]] = []
    for chunk in Batch.chunks(plan.created_sets, NOTE_CHUNK):
        payloads = [
            DeckChanges.NotePayload(
                deck=options.words_deck,
                model=options.model,
                fields=new_note_fields(item),
            )
            for item in chunk
        ]
        ids = changes.add_notes(payloads)
        created.extend(zip(chunk, ids, strict=True))
    return created


def _update_weak(changes: DeckChanges, plan: MiningPlan) -> list[tuple[MiningSet, dict[str, str]]]:
    updated: list[tuple[MiningSet, dict[str, str]]] = []
    for item in plan.weak:
        if item.note_id is None:
            continue
        patch = patch_fields(item)
        changes.update_fields(item.note_id, patch)
        updated.append((item, patch))
    return updated


def _new_cards(
    client: AnkiConnect,
    created_notes: list[tuple[MiningSet, int]],
    weak: list[MiningSet],
    before_cards: dict[int, set[int]],
) -> set[int]:
    new_cards = {
        card.id for _item, note_id in created_notes for card in _cards_for_notes(client, [note_id]).get(note_id, [])
    }
    for item in weak:
        if item.note_id is None:
            continue
        after = {card.id for card in _cards_for_notes(client, [item.note_id]).get(item.note_id, [])}
        new_cards.update(after - before_cards.get(item.note_id, set()))
    return new_cards


@dataclass(frozen=True)
class BatchManifestInput:
    """The write outcomes the manifest records."""

    backups: list[Path]
    templates_written: tuple[str, ...]
    created_notes: list[tuple[MiningSet, int]]
    updated: list[tuple[MiningSet, dict[str, str]]]
    cards_moved: dict[str, list[int]]
    suspended: list[int]
    new_cards: set[int]


def _batch_manifest(
    client: AnkiConnect,
    plan: MiningPlan,
    options: MiningApplyOptions,
    inputs: BatchManifestInput,
) -> dict[str, Any]:
    manifest_notes = [
        {
            "note_id": note_id,
            "lemma": item.lemma,
            "word": item.word,
            "classification": item.classification,
            "fields": new_note_fields(item),
            "cards": [card.id for card in _cards_for_notes(client, [note_id]).get(note_id, [])],
        }
        for item, note_id in inputs.created_notes
    ]
    manifest_updates = [
        {
            "note_id": item.note_id,
            "lemma": item.lemma,
            "fields": patch,
            "new_cards": [
                card.id
                for card in _cards_for_notes(client, [item.note_id]).get(item.note_id, [])
                if card.id in inputs.new_cards
            ],
        }
        for item, patch in inputs.updated
        if item.note_id is not None
    ]
    return {
        "applied": datetime.now(UTC).date().isoformat(),
        "model": options.model,
        "backups": [str(path) for path in inputs.backups],
        "templates_written": list(inputs.templates_written),
        "created": manifest_notes,
        "updated": manifest_updates,
        "moved": {deck: len(ids) for deck, ids in inputs.cards_moved.items()},
        "suspended": inputs.suspended,
        "skipped_existing": list(plan.skipped_existing),
    }


def _write_batch(client: AnkiConnect, plan: MiningPlan, options: MiningApplyOptions) -> MiningApplyReport:
    changes = DeckChanges(client)
    decks = _deck_names(options)
    backups = changes.backup(decks, options.backup_dir)
    changes.ensure_decks(decks)
    templates_written = tuple(
        template.name for template in plan.templates if changes.add_template(options.model, template)
    )
    before_cards = {item.note_id: _card_ids(client, item.note_id) for item in plan.weak if item.note_id is not None}
    created_notes = _create_notes(changes, plan, options)
    updated = _update_weak(changes, plan)
    sets_by_note: dict[int, MiningSet] = {note_id: item for item, note_id in created_notes}
    sets_by_note.update({item.note_id: item for item in plan.weak if item.note_id is not None})
    new_cards = _new_cards(client, created_notes, plan.weak, before_cards)
    cards_moved, suspended = _route_cards(
        client, changes, sets_by_note, new_cards, RouteOptions(dry_run=False, words_deck=options.words_deck)
    )
    manifest = _batch_manifest(
        client,
        plan,
        options,
        BatchManifestInput(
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
        raise MiningVerificationError(
            f"expected {len(plan.created_sets)} new notes, Anki created {len(created_notes)}",
            options.manifest_path,
        )
    return MiningApplyReport(
        dry_run=False,
        created=len(created_notes),
        updated=len(updated),
        cards_moved={deck: len(ids) for deck, ids in cards_moved.items()},
        cards_suspended=len(suspended),
        templates_written=templates_written,
        skipped_existing=plan.skipped_existing,
        manifest=options.manifest_path,
    )


def apply_mining_sets(
    client: AnkiConnect,
    sets: list[MiningSet],
    options: MiningApplyOptions,
) -> MiningApplyReport:
    """Validate, then write the batch (or describe exactly what would change)."""
    plan = _plan(client, sets, options)
    if options.dry_run:
        return _dry_run_report(plan)
    return _write_batch(client, plan, options)
