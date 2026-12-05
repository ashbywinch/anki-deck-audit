"""Apply authored sentence sets to the live collection.

The orchestration around :mod:`anki_deck_audit.sentences`: read the notes,
run the quality gate, back the decks up, add the missing card templates,
patch the example fields, move the new cards into the short-sentence decks,
and (optionally) suspend the listening word cards. Every mutation goes
through :class:`anki_deck_audit.deck_changes.DeckChanges`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypedDict

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.deck_changes import DeckChanges
from anki_deck_audit.sentences import Sentences
from anki_deck_audit.shared.batch import Batch


@dataclass(frozen=True)
class Remedy:
    """The sentence-set write path and its report records."""

    lang: str = "ru"

    MODEL = "Russian Vocabulary"
    LISTENING_ROOT = "_Русский Язык::Аудирование"
    SPEAKING_ROOT = "_Русский Язык::Говорение"
    LISTENING_DECK = "_Русский Язык::Аудирование::1. Short Sentences"
    SPEAKING_DECK = "_Русский Язык::Говорение::1. Short Sentences"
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

    @staticmethod
    def sentence_deck(length: int, *, listening: bool) -> str:
        """The length-graded deck a sentence belongs in."""
        if length <= Remedy.SHORT_MAX_CHARS:
            band = "1. Short Sentences"
        elif length <= Remedy.MEDIUM_MAX_CHARS:
            band = "2. Medium Sentences"
        else:
            band = "3. Long Sentences"
        return f"{Remedy.LISTENING_ROOT if listening else Remedy.SPEAKING_ROOT}::{band}"

    @staticmethod
    def route_default_sentence_cards(
        client: AnkiConnect, changes: DeckChanges, model: str, *, dry_run: bool
    ) -> dict[str, int]:
        """Move orphan sentence cards out of Default, by length and skill."""
        cards = client.cards_info(client.find_cards(f'deck:"{Remedy.DEFAULT_DECK}"'))
        by_deck: dict[str, list[int]] = {}
        for card in cards:
            ordinal = int(card["ord"])
            if card["modelName"] != model or ordinal not in Remedy.LENGTH_FIELD:
                continue
            length = int(str(card["fields"][Remedy.LENGTH_FIELD[ordinal]]["value"]) or 0)
            deck = Remedy.sentence_deck(length, listening=ordinal in Remedy.LISTENING_ORDS)
            by_deck.setdefault(deck, []).append(int(card["cardId"]))
        if not dry_run:
            for deck, card_ids in by_deck.items():
                changes.move_cards(card_ids, deck)
        return {deck: len(card_ids) for deck, card_ids in by_deck.items()}

    @staticmethod
    def sentence_templates(slots: tuple[tuple[int, str, str], ...]) -> tuple[DeckChanges.CardTemplate, ...]:
        """Top-level-TTS card templates for the requested sentence slots."""
        out: list[DeckChanges.CardTemplate] = []
        for slot, exs, tra in slots:
            suffix = "" if slot == 1 else str(slot)
            tts = "{{tts ru_RU:" + exs + "}}"
            out.append(
                DeckChanges.CardTemplate(
                    name=f"Listening{suffix}",
                    front='<div class="center">{{' + exs + "}}</div>\n" + tts,
                    back='<div class="center">{{' + exs + "}}</div>\n" + '<div class="center">{{' + tra + "}}</div>",
                )
            )
            out.append(
                DeckChanges.CardTemplate(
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

    @staticmethod
    def _templates() -> tuple[DeckChanges.CardTemplate, ...]:
        """The slot-3/4 card templates, shaped like the working Basic TTS card."""
        return Remedy.sentence_templates(((3, "Third Exs", "Third Tra"), (4, "Fourth Exs", "Fourth Tra")))

    class RemedyBlockedError(RuntimeError):
        """The authored sets failed the quality gate; nothing was written."""

        def __init__(self, findings: list[Sentences.Finding]) -> None:
            self.findings: list[Sentences.Finding] = findings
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

    @staticmethod
    def note_fields(client: AnkiConnect, note_ids: list[int]) -> dict[int, dict[str, str]]:
        """Field values for the requested notes, keyed by note id."""
        ordered = sorted(set(note_ids))
        return {
            int(info["noteId"]): {name: value["value"] for name, value in info["fields"].items()}
            for start in range(0, len(ordered), Remedy.NOTE_CHUNK)
            for info in client.notes_info(ordered[start : start + Remedy.NOTE_CHUNK])
        }

    @staticmethod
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
        model: str = "Russian Vocabulary"
        listening_deck: str = "_Русский Язык::Аудирование::1. Short Sentences"
        speaking_deck: str = "_Русский Язык::Говорение::1. Short Sentences"

    @staticmethod
    def _dry_run_report(
        client: AnkiConnect,
        sets: list[Sentences.SentenceSet],
        options: RemedyApplyOptions,
        pending: dict[int, dict[str, str]],
        expected_cards: int,
    ) -> Remedy.RemedyReport:
        changes = DeckChanges(client)
        word_cards = [
            card_id
            for sentence_set in sets
            for card_id in Remedy._cards_by_ord(client, sentence_set.note_id).get(Remedy.WORD_CARD_ORD, [])
        ]
        states = client.are_suspended(word_cards) if word_cards else []
        to_suspend = sum(1 for state in states if not state) if options.suspend_words else 0
        return Remedy.RemedyReport(
            dry_run=True,
            notes=tuple(sentence_set.note_id for sentence_set in sets),
            fields_changed=sum(len(patch) for patch in pending.values()),
            templates_written=tuple(
                template.name
                for template in Remedy._templates()
                if DeckChanges.template_differs(client, options.model, template)
            ),
            cards_created=expected_cards,
            cards_moved={
                options.listening_deck: expected_cards // 2,
                options.speaking_deck: expected_cards // 2,
            },
            orphans_routed=Remedy.route_default_sentence_cards(client, changes, options.model, dry_run=True),
            word_cards_suspended=to_suspend,
            manifest=None,
        )

    class ManifestNote(TypedDict):
        note_id: int
        word: str
        slots: list[int]
        fields: dict[str, str]
        new_cards: list[int]

    class RemedyManifest(TypedDict):
        applied: str
        model: str
        backups: list[str]
        notes: list[Any]

    @dataclass(frozen=True)
    class WrittenSets:
        """What a remedy write produced, before the manifest is built."""

        manifest_notes: list[Remedy.ManifestNote]
        moved: dict[str, int]
        created_cards: list[int]
        word_cards: list[int]

    @staticmethod
    def _write_sets(
        client: AnkiConnect,
        changes: DeckChanges,
        sets: list[Sentences.SentenceSet],
        pending: dict[int, dict[str, str]],
        options: RemedyApplyOptions,
    ) -> Remedy.WrittenSets:
        manifest_notes: list[Remedy.ManifestNote] = []
        moved: dict[str, int] = {}
        created_cards: list[int] = []
        word_cards: list[int] = []
        for sentence_set in sets:
            patch = pending.get(sentence_set.note_id)
            if not patch:
                continue
            before = {card_id for ids in Remedy._cards_by_ord(client, sentence_set.note_id).values() for card_id in ids}
            changes.update_fields(sentence_set.note_id, patch)
            after = Remedy._cards_by_ord(client, sentence_set.note_id)
            new_by_ord = {
                ordinal: [card_id for card_id in ids if card_id not in before] for ordinal, ids in after.items()
            }
            new_cards = [card_id for ids in new_by_ord.values() for card_id in ids]
            listening = [card_id for ordinal in Remedy.LISTENING_ORDS for card_id in new_by_ord.get(ordinal, [])]
            speaking = [card_id for ordinal in Remedy.SPEAKING_ORDS for card_id in new_by_ord.get(ordinal, [])]
            changes.move_cards(listening, options.listening_deck)
            changes.move_cards(speaking, options.speaking_deck)
            moved[options.listening_deck] = moved.get(options.listening_deck, 0) + len(listening)
            moved[options.speaking_deck] = moved.get(options.speaking_deck, 0) + len(speaking)
            created_cards.extend(new_cards)
            word_cards.extend(after.get(Remedy.WORD_CARD_ORD, []))
            manifest_notes.append(
                Remedy.ManifestNote(
                    note_id=sentence_set.note_id,
                    word=sentence_set.word,
                    slots=list(sentence_set.slots),
                    fields=patch,
                    new_cards=new_cards,
                )
            )
        return Remedy.WrittenSets(
            manifest_notes=manifest_notes, moved=moved, created_cards=created_cards, word_cards=word_cards
        )

    @staticmethod
    def apply_sentence_sets(
        client: AnkiConnect,
        sets: list[Sentences.SentenceSet],
        options: RemedyApplyOptions,
    ) -> Remedy.RemedyReport:
        """Validate the batch, then write it (or describe exactly what would change)."""
        fields_by_note = Remedy.note_fields(client, [sentence_set.note_id for sentence_set in sets])
        findings = Sentences.validate_all(sets, fields_by_note)
        if findings:
            raise Remedy.RemedyBlockedError(findings)

        changes = DeckChanges(client)
        updates = {
            sentence_set.note_id: sentence_set.field_updates(fields_by_note[sentence_set.note_id])
            for sentence_set in sets
        }
        pending = {note_id: patch for note_id, patch in updates.items() if patch}
        expected_cards = 2 * sum(
            1 for patch in pending.values() for name in patch if name in {"Second Exs", "Third Exs", "Fourth Exs"}
        )
        if options.dry_run:
            return Remedy._dry_run_report(client, sets, options, pending, expected_cards)

        backups = changes.backup([options.listening_deck, options.speaking_deck], options.backup_dir)
        changes.ensure_decks([options.listening_deck, options.speaking_deck])
        added_templates = tuple(
            template.name for template in Remedy._templates() if changes.add_template(options.model, template)
        )
        orphans = Remedy.route_default_sentence_cards(client, changes, options.model, dry_run=False)
        written = Remedy._write_sets(client, changes, sets, pending, options)
        suspended = changes.suspend_cards(written.word_cards) if options.suspend_words else 0
        manifest = Remedy.RemedyManifest(
            applied=datetime.now(UTC).date().isoformat(),
            model=options.model,
            backups=[str(path) for path in backups],
            notes=written.manifest_notes,
        )
        Batch.write_json(options.manifest_path, manifest)
        report = Remedy.RemedyReport(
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
            raise Remedy.RemedyVerificationError(expected_cards, len(written.created_cards), options.manifest_path)
        return report
