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
        self._base_url = base_url.rstrip("/")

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

    def notes_info(self, notes: list[int]) -> list[dict[str, Any]]:
        return self.invoke("notesInfo", notes=notes)

    def cards_info(self, cards: list[int]) -> list[dict[str, Any]]:
        return self.invoke("cardsInfo", cards=cards)

    def latest_review_id(self, deck: str) -> int:
        return self.invoke("getLatestReviewID", deck=deck)

    def card_reviews(self, deck: str, start_id: int) -> list[list[Any]]:
        return self.invoke("cardReviews", deck=deck, startID=start_id)