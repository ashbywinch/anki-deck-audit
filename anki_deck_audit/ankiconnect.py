"""AnkiConnect HTTP client.

Talks to the AnkiConnect add-on's local HTTP server (default port 8765).
JSON over HTTP, API version 6 — see the add-on README for the action list.
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any

DEFAULT_URL = "http://127.0.0.1:8765"


class AnkiConnectError(RuntimeError):
    """AnkiConnect reported an error or is unreachable."""


class AnkiConnect:
    """Minimal client for the AnkiConnect add-on."""

    def __init__(self, base_url: str = DEFAULT_URL) -> None:
        self._base_url: str = base_url.rstrip("/")

    def invoke(self, action: str, **params: Any) -> Any:
        """Call an AnkiConnect action with keyword params; return its result."""
        payload = json.dumps({"action": action, "version": 6, "params": params}).encode("utf-8")
        request = urllib.request.Request(
            self._base_url, data=payload, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                body = json.load(response)
        except OSError as exc:
            raise AnkiConnectError(f"AnkiConnect unreachable at {self._base_url}: {exc}") from exc
        if body.get("error"):
            raise AnkiConnectError(f"{action}: {body['error']}")
        return body["result"]

    def deck_names(self) -> list[str]:
        return self.invoke("deckNames")

    def find_notes(self, query: str) -> list[int]:
        return self.invoke("findNotes", query=query)

    def find_cards(self, query: str) -> list[int]:
        return self.invoke("findCards", query=query)

    def add_notes(self, notes: list[dict[str, Any]]) -> list[int | None]:
        """``addNotes`` — one id per payload, ``None`` where Anki refused."""
        return self.invoke("addNotes", notes=notes)

    def can_add_notes(self, notes: list[dict[str, Any]]) -> list[bool]:
        return self.invoke("canAddNotes", notes=notes)

    def update_note_fields(self, note_id: int, fields: dict[str, str]) -> None:
        self.invoke("updateNoteFields", note={"id": note_id, "fields": fields})

    def delete_notes(self, notes: list[int]) -> None:
        """Delete notes; used only to remove non-word cards created by mistake."""
        self.invoke("deleteNotes", notes=list(notes))

    def suspend(self, cards: list[int]) -> bool:
        """Suspend cards; AnkiConnect mutates the list it receives, so copy it."""
        return self.invoke("suspend", cards=list(cards))

    def unsuspend(self, cards: list[int]) -> bool:
        return self.invoke("unsuspend", cards=list(cards))

    def set_card_queue(self, card_id: int, queue: int) -> bool:
        """Set one card's queue directly (0 = new, -1 = suspended).

        Anki 26.09's AnkiConnect ``unsuspend`` calls the obsolete
        ``requireReset()`` and can leave the collection locked; the specific
        queue update avoids that UI reset.
        """
        result = self.invoke(
            "setSpecificValueOfCard",
            card=card_id,
            keys=["queue"],
            newValues=[queue],
            warning_check=True,
        )
        return bool(result and result[0] is True)

    def are_suspended(self, cards: list[int]) -> list[bool | None]:
        return self.invoke("areSuspended", cards=list(cards))

    def change_deck(self, cards: list[int], deck: str) -> None:
        self.invoke("changeDeck", cards=list(cards), deck=deck)

    def create_deck(self, name: str) -> int:
        return self.invoke("createDeck", deck=name)

    def model_templates(self, model: str) -> dict[str, dict[str, str]]:
        return self.invoke("modelTemplates", modelName=model)

    def add_model_template(self, model: str, name: str, front: str, back: str) -> None:
        self.invoke(
            "modelTemplateAdd",
            modelName=model,
            template={"Name": name, "Front": front, "Back": back},
        )

    def update_model_templates(self, model: str, templates: dict[str, dict[str, str]]) -> None:
        """Update existing card templates; ``modelTemplateAdd`` only adds."""
        self.invoke("updateModelTemplates", model={"name": model, "templates": templates})

    def reviews_of_cards(self, cards: list[int]) -> dict[int, list[dict[str, Any]]]:
        """Per-card review log, keyed by card id (AnkiConnect keys are strings)."""
        raw: dict[str, list[dict[str, Any]]] = self.invoke("getReviewsOfCards", cards=list(cards))
        return {int(card): rows for card, rows in raw.items()}

    def export_package(self, deck: str, path: str, *, include_sched: bool = True) -> bool:
        return self.invoke("exportPackage", deck=deck, path=path, includeSched=include_sched)

    def notes_info(self, notes: list[int]) -> list[dict[str, Any]]:
        return self.invoke("notesInfo", notes=notes)

    def cards_info(self, cards: list[int]) -> list[dict[str, Any]]:
        return self.invoke("cardsInfo", cards=cards)

    def latest_review_id(self, deck: str) -> int:
        return self.invoke("getLatestReviewID", deck=deck)

    def sync(self) -> None:
        """Normal AnkiWeb sync; a full sync is never forced."""
        self.invoke("sync")

    def card_reviews(self, deck: str, start_id: int) -> list[list[Any]]:
        return self.invoke("cardReviews", deck=deck, startID=start_id)