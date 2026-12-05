"""AnkiConnect HTTP client.

Talks to the AnkiConnect add-on's local HTTP server (default port 8765).
JSON over HTTP, API version 6 — see the add-on README for the action list.
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any, NamedTuple, TypedDict


class AnkiConnect:
    """Minimal client for the AnkiConnect add-on."""

    DEFAULT_URL = "http://127.0.0.1:8765"
    VERSION = 6

    class Request(TypedDict):
        """The JSON envelope every AnkiConnect call sends."""

        action: str
        version: int
        params: dict[str, Any]

    class NoteOptions(TypedDict):
        """The duplicate policy for one new note."""

        allowDuplicate: bool

    class NotePayload(TypedDict):
        """One note payload for addNotes/canAddNotes."""

        deckName: str
        modelName: str
        fields: dict[str, str]
        options: AnkiConnect.NoteOptions

    class NoteUpdate(TypedDict):
        """The note object updateNoteFields expects."""

        id: int
        fields: dict[str, str]

    class Template(TypedDict):
        """One card template's Front/Back content."""

        Front: str
        Back: str

    class TemplateSpec(TypedDict):
        """The named template payload modelTemplateAdd expects."""

        Name: str
        Front: str
        Back: str

    class ModelTemplates(TypedDict):
        """The modelTemplates map updateModelTemplates expects."""

        name: str
        templates: dict[str, Any]

    class Actions:
        """The action table: method name -> (Anki action, positional params)."""

        class Action(NamedTuple):
            name: str
            params: tuple[str, ...]

        DECK_NAMES = Action("deckNames", ())
        FIND_NOTES = Action("findNotes", ("query",))
        FIND_CARDS = Action("findCards", ("query",))
        ADD_NOTES = Action("addNotes", ("notes",))
        CAN_ADD_NOTES = Action("canAddNotes", ("notes",))
        DELETE_NOTES = Action("deleteNotes", ("notes",))
        SUSPEND = Action("suspend", ("cards",))
        UNSUSPEND = Action("unsuspend", ("cards",))
        ARE_SUSPENDED = Action("areSuspended", ("cards",))
        CHANGE_DECK = Action("changeDeck", ("cards", "deck"))
        CREATE_DECK = Action("createDeck", ("deck",))
        MODEL_TEMPLATES = Action("modelTemplates", ("modelName",))
        NOTES_INFO = Action("notesInfo", ("notes",))
        CARDS_INFO = Action("cardsInfo", ("cards",))
        LATEST_REVIEW_ID = Action("getLatestReviewID", ("deck",))
        SYNC = Action("sync", ())

    class Error(RuntimeError):
        """AnkiConnect reported an error or is unreachable."""

    class Transport:
        """The HTTP boundary: one JSON request in, one result out."""

        def __init__(self, base_url: str) -> None:
            self.base_url: str = base_url.rstrip("/")

        def send(self, request: AnkiConnect.Request) -> Any:
            payload = json.dumps(request).encode("utf-8")
            http_request = urllib.request.Request(
                self.base_url, data=payload, headers={"Content-Type": "application/json"}
            )
            try:
                with urllib.request.urlopen(http_request, timeout=120) as response:
                    body = json.load(response)
            except OSError as exc:
                raise AnkiConnect.Error(f"AnkiConnect unreachable at {self.base_url}: {exc}") from exc
            if body.get("error"):
                raise AnkiConnect.Error(f"{request['action']}: {body['error']}")
            return body["result"]

    def __init__(self, base_url: str = DEFAULT_URL) -> None:
        self.transport: AnkiConnect.Transport = self.Transport(base_url)

    def _request(self, action: str, **params: Any) -> Request:
        return self.Request(action=action, version=self.VERSION, params=params)

    def invoke(self, action: str, **params: Any) -> Any:
        """Call an AnkiConnect action with keyword params; return its result."""
        return self.transport.send(self._request(action, **params))

    def __getattr__(self, name: str) -> Any:
        """Resolve the thin read/write methods from the action table."""
        entry = getattr(self.Actions, name.upper(), None)
        if entry is None:
            raise AttributeError(name)

        def call(*args: Any, **params: Any) -> Any:
            if len(args) > len(entry.params):
                raise TypeError(f"{name} takes at most {len(entry.params)} positional arguments")
            bound = dict(zip(entry.params, args, strict=False)) | params
            return self.invoke(entry.name, **bound)

        return call

    def update_note_fields(self, note_id: int, fields: dict[str, str]) -> None:
        self.transport.send(self._request("updateNoteFields", note=self.NoteUpdate(id=note_id, fields=fields)))

    def queue_card(self, card_id: int, queue: int) -> bool:
        """Set one card's queue directly (0 = new, -1 = suspended).

        Anki 26.09's AnkiConnect ``unsuspend`` calls the obsolete
        ``requireReset()`` and can leave the collection locked; the specific
        queue update avoids that UI reset.
        """
        result = self.transport.send(
            self._request(
                "setSpecificValueOfCard",
                card=card_id,
                keys=["queue"],
                newValues=[queue],
                warning_check=True,
            )
        )
        return bool(result and result[0] is True)

    def add_model_template(self, model: str, template: TemplateSpec) -> None:
        self.transport.send(self._request("modelTemplateAdd", modelName=model, template=template))

    def update_model_templates(self, model: ModelTemplates) -> None:
        """Update existing card templates; ``modelTemplateAdd`` only adds."""
        self.transport.send(self._request("updateModelTemplates", model=model))

    class ReviewRow(NamedTuple):
        """One cardReviews row: the tuple AnkiConnect returns, named."""

        time: int
        card_id: int
        usn: int
        button: int
        new_interval: int
        prev_interval: int
        factor: int
        duration: int
        review_type: int

    def card_reviews(self, deck: str, start_id: int) -> list[ReviewRow]:
        """The named review rows for one deck."""
        rows = self.transport.send(self._request("cardReviews", deck=deck, startID=start_id))
        return [self.ReviewRow(*row) for row in rows]

    def reviews_of_cards(self, cards: list[int]) -> dict[int, list[dict[str, Any]]]:
        """Per-card review log, keyed by card id (AnkiConnect keys are strings)."""
        raw: dict[str, list[dict[str, Any]]] = self.transport.send(
            self._request("getReviewsOfCards", cards=list(cards))
        )
        return {int(card): rows for card, rows in raw.items()}
