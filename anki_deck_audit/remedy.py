"""Apply authored sentence sets to the live collection.

The orchestration around :mod:`anki_deck_audit.sentences`: read the notes,
run the quality gate, back the decks up, add the missing card templates,
patch the example fields, move the new cards into the short-sentence decks,
and (optionally) suspend the listening word cards. Every mutation goes
through :class:`anki_deck_audit.writes.DeckChanges`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.batch import write_json
from anki_deck_audit.sentences import (
    Finding,
    SentenceSet,
    field_updates,
    validate_all,
)
from anki_deck_audit.writes import CardTemplate, DeckChanges, template_differs

MODEL = "Russian Vocabulary"
LISTENING_ROOT = "_Русский Язык::Аудирование"
SPEAKING_ROOT = "_Русский Язык::Говорение"
LISTENING_DECK = f"{LISTENING_ROOT}::1. Short Sentences"
SPEAKING_DECK = f"{SPEAKING_ROOT}::1. Short Sentences"
DEFAULT_DECK = "Default"
WORD_CARD_ORD = 0
LISTENING_ORDS = frozenset({4, 6, 8})
SPEAKING_ORDS = frozenset({5, 7, 9})
# Sentence cards that Anki generates for a newly added template land in
# Default unless they belong to a note the batch is editing. Route them by
# the same length bands the slot-1 cards use.
LENGTH_FIELD = {4: "Length 2", 5: "Length 2", 6: "Length 3", 7: "Length 3", 8: "Length 4", 9: "Length 4"}
NOTE_CHUNK = 100
SHORT_MAX_CHARS = 39
MEDIUM_MAX_CHARS = 57


def sentence_deck(length: int, *, listening: bool) -> str:
    """The length-graded deck a sentence belongs in."""
    if length <= SHORT_MAX_CHARS:
        band = "1. Short Sentences"
    elif length <= MEDIUM_MAX_CHARS:
        band = "2. Medium Sentences"
    else:
        band = "3. Long Sentences"
    return f"{LISTENING_ROOT if listening else SPEAKING_ROOT}::{band}"


def route_default_sentence_cards(
    client: AnkiConnect, changes: DeckChanges, model: str, *, dry_run: bool
) -> dict[str, int]:
    """Move orphan sentence cards out of Default, by length and skill."""
    cards = client.cards_info(client.find_cards(f'deck:"{DEFAULT_DECK}"'))
    by_deck: dict[str, list[int]] = {}
    for card in cards:
        ordinal = int(card["ord"])
        if card["modelName"] != model or ordinal not in LENGTH_FIELD:
            continue
        length = int(str(card["fields"][LENGTH_FIELD[ordinal]]["value"]) or 0)
        deck = sentence_deck(length, listening=ordinal in LISTENING_ORDS)
        by_deck.setdefault(deck, []).append(int(card["cardId"]))
    if not dry_run:
        for deck, card_ids in by_deck.items():
            changes.move_cards(card_ids, deck)
    return {deck: len(card_ids) for deck, card_ids in by_deck.items()}


def sentence_templates(slots: tuple[tuple[int, str, str], ...]) -> tuple[CardTemplate, ...]:
    """Top-level-TTS card templates for the requested sentence slots."""
    out: list[CardTemplate] = []
    for slot, exs, tra in slots:
        suffix = "" if slot == 1 else str(slot)
        tts = "{{tts ru_RU:" + exs + "}}"
        out.append(
            CardTemplate(
                name=f"Listening{suffix}",
                front='<div class="center">{{' + exs + "}}</div>\n" + tts,
                back='<div class="center">{{' + exs + "}}</div>\n" + '<div class="center">{{' + tra + "}}</div>",
            )
        )
        out.append(
            CardTemplate(
                name=f"Speaking{suffix}",
                front='<div class="center">{{' + tra + "}}</div>",
                back='<div class="center">{{'
                + tra
                + "}}</div>\n<br/>\n"
                + '<div class="center">{{'
                + exs
                + "}}</div>\n"
                + tts,
            )
        )
    return tuple(out)


def _templates() -> tuple[CardTemplate, ...]:
    """The slot-3/4 card templates, shaped like the working Basic TTS card."""
    return sentence_templates(((3, "Third Exs", "Third Tra"), (4, "Fourth Exs", "Fourth Tra")))


REMEDY_TEMPLATES = _templates()


class RemedyBlockedError(RuntimeError):
    """The authored sets failed the quality gate; nothing was written."""

    def __init__(self, findings: list[Finding]) -> None:
        self.findings: list[Finding] = findings
        preview = "; ".join(str(finding) for finding in findings[:5])
        super().__init__(f"{len(findings)} findings, nothing written: {preview}")


class RemedyVerificationError(RuntimeError):
    """Fields landed but Anki generated fewer cards than the slots require."""

    def __init__(self, expected: int, generated: int, manifest: Path) -> None:
        self.expected: int = expected
        self.generated: int = generated
        self.manifest: Path = manifest
        super().__init__(
            f"expected {expected} new cards, Anki generated {generated}; "
            f"state recorded in {manifest} — inspect before re-running"
        )


@dataclass(frozen=True)
class RemedyReport:
    dry_run: bool
    notes: tuple[int, ...]
    fields_changed: int
    templates_written: tuple[str, ...]
    cards_created: int
    cards_moved: dict[str, int]
    orphans_routed: dict[str, int]
    word_cards_suspended: int
    manifest: Path | None

    def lines(self) -> list[str]:
        mode = "DRY RUN — nothing written" if self.dry_run else "applied"
        lines = [
            f"{mode}: {len(self.notes)} notes, {self.fields_changed} fields, "
            f"{self.cards_created} new cards, {self.word_cards_suspended} word cards suspended"
        ]
        if self.templates_written:
            lines.append(f"  templates written: {', '.join(self.templates_written)}")
        for deck, count in sorted(self.cards_moved.items()):
            lines.append(f"  {count:4d} cards -> {deck}")
        for deck, count in sorted(self.orphans_routed.items()):
            lines.append(f"  {count:4d} orphan cards -> {deck}")
        if self.manifest:
            lines.append(f"  manifest: {self.manifest}")
        return lines


def note_fields(client: AnkiConnect, note_ids: list[int]) -> dict[int, dict[str, str]]:
    """Field values for the requested notes, keyed by note id."""
    ordered = sorted(set(note_ids))
    return {
        int(info["noteId"]): {name: value["value"] for name, value in info["fields"].items()}
        for start in range(0, len(ordered), NOTE_CHUNK)
        for info in client.notes_info(ordered[start : start + NOTE_CHUNK])
    }


def _cards_by_ord(client: AnkiConnect, note_id: int) -> dict[int, list[int]]:
    cards = client.cards_info(client.find_cards(f"nid:{note_id}"))
    out: dict[int, list[int]] = {}
    for card in cards:
        out.setdefault(int(card["ord"]), []).append(int(card["cardId"]))
    return out


@dataclass(frozen=True)
class RemedyApplyOptions:
    """Everything a remedy write needs beyond the sentence sets."""

    dry_run: bool
    suspend_words: bool
    backup_dir: Path
    manifest_path: Path
    model: str = MODEL
    listening_deck: str = LISTENING_DECK
    speaking_deck: str = SPEAKING_DECK


def _dry_run_report(
    client: AnkiConnect,
    sets: list[SentenceSet],
    options: RemedyApplyOptions,
    pending: dict[int, dict[str, str]],
    expected_cards: int,
) -> RemedyReport:
    changes = DeckChanges(client)
    word_cards = [
        card_id
        for sentence_set in sets
        for card_id in _cards_by_ord(client, sentence_set.note_id).get(WORD_CARD_ORD, [])
    ]
    states = client.are_suspended(word_cards) if word_cards else []
    to_suspend = sum(1 for state in states if not state) if options.suspend_words else 0
    return RemedyReport(
        dry_run=True,
        notes=tuple(sentence_set.note_id for sentence_set in sets),
        fields_changed=sum(len(patch) for patch in pending.values()),
        templates_written=tuple(
            template.name for template in REMEDY_TEMPLATES if template_differs(client, options.model, template)
        ),
        cards_created=expected_cards,
        cards_moved={
            options.listening_deck: expected_cards // 2,
            options.speaking_deck: expected_cards // 2,
        },
        orphans_routed=route_default_sentence_cards(client, changes, options.model, dry_run=True),
        word_cards_suspended=to_suspend,
        manifest=None,
    )


@dataclass(frozen=True)
class WrittenSets:
    """What a remedy write produced, before the manifest is built."""

    manifest_notes: list[dict[str, Any]]
    moved: dict[str, int]
    created_cards: list[int]
    word_cards: list[int]


def _write_sets(
    client: AnkiConnect,
    changes: DeckChanges,
    sets: list[SentenceSet],
    pending: dict[int, dict[str, str]],
    options: RemedyApplyOptions,
) -> WrittenSets:
    manifest_notes: list[dict[str, Any]] = []
    moved: dict[str, int] = {}
    created_cards: list[int] = []
    word_cards: list[int] = []
    for sentence_set in sets:
        patch = pending.get(sentence_set.note_id)
        if not patch:
            continue
        before = {card_id for ids in _cards_by_ord(client, sentence_set.note_id).values() for card_id in ids}
        changes.update_fields(sentence_set.note_id, patch)
        after = _cards_by_ord(client, sentence_set.note_id)
        new_by_ord = {ordinal: [card_id for card_id in ids if card_id not in before] for ordinal, ids in after.items()}
        new_cards = [card_id for ids in new_by_ord.values() for card_id in ids]
        listening = [card_id for ordinal in LISTENING_ORDS for card_id in new_by_ord.get(ordinal, [])]
        speaking = [card_id for ordinal in SPEAKING_ORDS for card_id in new_by_ord.get(ordinal, [])]
        changes.move_cards(listening, options.listening_deck)
        changes.move_cards(speaking, options.speaking_deck)
        moved[options.listening_deck] = moved.get(options.listening_deck, 0) + len(listening)
        moved[options.speaking_deck] = moved.get(options.speaking_deck, 0) + len(speaking)
        created_cards.extend(new_cards)
        word_cards.extend(after.get(WORD_CARD_ORD, []))
        manifest_notes.append(
            {
                "note_id": sentence_set.note_id,
                "word": sentence_set.word,
                "slots": list(sentence_set.slots),
                "fields": patch,
                "new_cards": new_cards,
            }
        )
    return WrittenSets(manifest_notes=manifest_notes, moved=moved, created_cards=created_cards, word_cards=word_cards)


# lucidlint: ignore complexity the write order is the audited mutation sequence
def apply_sentence_sets(
    client: AnkiConnect,
    sets: list[SentenceSet],
    options: RemedyApplyOptions,
) -> RemedyReport:
    """Validate the batch, then write it (or describe exactly what would change)."""
    fields_by_note = note_fields(client, [sentence_set.note_id for sentence_set in sets])
    findings = validate_all(sets, fields_by_note)
    if findings:
        raise RemedyBlockedError(findings)

    changes = DeckChanges(client)
    updates = {
        sentence_set.note_id: field_updates(sentence_set, fields_by_note[sentence_set.note_id]) for sentence_set in sets
    }
    pending = {note_id: patch for note_id, patch in updates.items() if patch}
    expected_cards = 2 * sum(
        1 for patch in pending.values() for name in patch if name in {"Second Exs", "Third Exs", "Fourth Exs"}
    )
    if options.dry_run:
        return _dry_run_report(client, sets, options, pending, expected_cards)

    backups = changes.backup([options.listening_deck, options.speaking_deck], options.backup_dir)
    changes.ensure_decks([options.listening_deck, options.speaking_deck])
    added_templates = tuple(
        template.name for template in REMEDY_TEMPLATES if changes.add_template(options.model, template)
    )
    orphans = route_default_sentence_cards(client, changes, options.model, dry_run=False)
    written = _write_sets(client, changes, sets, pending, options)
    suspended = changes.suspend_cards(written.word_cards) if options.suspend_words else 0
    manifest = {
        "applied": datetime.now(UTC).date().isoformat(),
        "model": options.model,
        "backups": [str(path) for path in backups],
        "notes": written.manifest_notes,
    }
    write_json(options.manifest_path, manifest)
    report = RemedyReport(
        dry_run=False,
        notes=tuple(sentence_set.note_id for sentence_set in sets),
        fields_changed=sum(len(patch) for patch in pending.values()),
        templates_written=added_templates,
        cards_created=len(written.created_cards),
        cards_moved=written.moved,
        orphans_routed=orphans,
        word_cards_suspended=suspended,
        manifest=options.manifest_path,
    )
    if expected_cards and len(written.created_cards) < expected_cards:
        raise RemedyVerificationError(expected_cards, len(written.created_cards), options.manifest_path)
    return report
