"""The only path that changes the Anki collection.

Reads live in :mod:`anki_deck_audit.pull`; every mutation — adding notes,
updating fields, adding card templates, moving cards, suspending cards,
exporting backups — goes through :class:`DeckChanges`. Keeping the write
surface in one place is what makes the audit's read-only default and the
import/remedy commands' explicit writes auditable.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from anki_deck_audit.ankiconnect import AnkiConnect


@dataclass(frozen=True)
class DeckChanges:
    """Mutation operations over one AnkiConnect client."""

    client: AnkiConnect

    class Error(RuntimeError):
        """Anki refused a planned write, so nothing else was applied."""

    @dataclass(frozen=True)
    class NotePayload:
        """One note to add: target deck, note type, and field values."""

        deck: str
        model: str
        fields: Any
        allow_duplicate: bool = True

        def to_dict(self) -> AnkiConnect.NotePayload:
            return AnkiConnect.NotePayload(
                deckName=self.deck,
                modelName=self.model,
                fields=dict(self.fields),
                options=AnkiConnect.NoteOptions(allowDuplicate=self.allow_duplicate),
            )

    @dataclass(frozen=True)
    class CardTemplate:
        """One card template to add to an existing note type."""

        name: str
        front: str
        back: str

    @staticmethod
    def template_differs(client: AnkiConnect, model: str, template: CardTemplate) -> bool:
        """True when ``template`` is absent or its live Front/Back differs."""
        existing = client.model_templates(model).get(template.name)
        return existing != AnkiConnect.Template(Front=template.front, Back=template.back)

    def backup(self, decks: list[str], out_dir: Path) -> list[Path]:
        """Export each deck as .apkg (scheduling included) before mutating.

        AnkiConnect resolves export paths against Anki's collection.media
        folder, not the client — pass absolute paths or the file lands on
        the server side.
        """
        out_dir.mkdir(parents=True, exist_ok=True)
        exported: list[Path] = []
        for deck in decks:
            path = (out_dir / f"{deck.replace('::', '__')}.apkg").resolve()
            self.client.invoke("exportPackage", deck=deck, path=str(path), includeSched=True)
            exported.append(path)
        return exported

    def ensure_decks(self, names: list[str]) -> list[str]:
        """Create the decks that do not exist yet; return the created names."""
        known = set(self.client.deck_names())
        created: list[str] = []
        for name in names:
            if name not in known:
                self.client.create_deck(name)
                known.add(name)
                created.append(name)
        return created

    def add_notes(self, notes: list[NotePayload]) -> list[int]:
        """Gate with ``canAddNotes``, then add; raise before writing if blocked."""
        payloads = [note.to_dict() for note in notes]
        allowed = self.client.can_add_notes(payloads)
        blocked = [notes[i].fields for i, ok in enumerate(allowed) if not ok]
        if blocked:
            raise self.Error(f"canAddNotes blocked {len(blocked)} notes, e.g. {blocked[:3]}")
        created = self.client.add_notes(payloads)
        missing = [i for i, note_id in enumerate(created) if note_id is None]
        if missing:
            raise self.Error(f"addNotes returned no id for {len(missing)} notes, e.g. {missing[:3]}")
        return [int(note_id) for note_id in created if note_id is not None]

    def update_fields(self, note_id: int, fields: dict[str, str]) -> None:
        self.client.update_note_fields(note_id, fields)

    def delete_notes(self, note_ids: list[int]) -> int:
        """Delete notes (and their cards); returns how many were requested."""
        if note_ids:
            self.client.delete_notes(note_ids)
        return len(note_ids)

    def add_template(self, model: str, template: CardTemplate) -> bool:
        """Add a card template, or update it in place when its content differs.

        AnkiConnect's ``modelTemplateAdd`` only adds a *new* template; an
        existing name needs ``updateModelTemplates``.  Mixing them up makes a
        template update look successful while the live card keeps rendering
        the old content.
        """
        existing = self.client.model_templates(model).get(template.name)
        if existing is not None:
            if existing.get("Front") == template.front and existing.get("Back") == template.back:
                return False
            self.client.update_model_templates(
                AnkiConnect.ModelTemplates(
                    name=model,
                    templates={template.name: AnkiConnect.Template(Front=template.front, Back=template.back)},
                )
            )
            return True
        self.client.add_model_template(
            model,
            AnkiConnect.TemplateSpec(Name=template.name, Front=template.front, Back=template.back),
        )
        return True

    def move_cards(self, cards: list[int], deck: str) -> None:
        if cards:
            self.client.change_deck(cards, deck)

    def _change_suspension(self, cards: list[int], *, suspend: bool) -> int:
        """Flip the cards whose current state is not the target; return the count."""
        if not cards:
            return 0
        states = self.client.are_suspended(cards)
        selected = [card for card, state in zip(cards, states, strict=True) if ((not state) if suspend else state)]
        if selected:
            if suspend:
                self.client.suspend(selected)
            else:
                self.client.unsuspend(selected)
        return len(selected)

    def suspend_cards(self, cards: list[int]) -> int:
        """Suspend the still-active cards; return how many changed state."""
        return self._change_suspension(cards, suspend=True)

    def unsuspend_cards(self, cards: list[int]) -> int:
        """Unsuspend the currently suspended cards; return how many changed."""
        return self._change_suspension(cards, suspend=False)

    def release_new_cards(self, cards: list[int]) -> int:
        """Return never-seen cards to the new queue without a UI reset.

        ``unsuspend`` is unsafe on Anki 26.09; setting ``queue=0`` directly
        is the equivalent operation for a card whose type is already new.
        """
        released = 0
        for card in cards:
            if self.client.queue_card(card, 0):
                released += 1
        return released

    def suspended(self, cards: list[int]) -> dict[int, bool]:
        """Suspension state per card; a missing card reports ``False``."""
        states = self.client.are_suspended(cards)
        return {card: bool(state) for card, state in zip(cards, states, strict=True)}
