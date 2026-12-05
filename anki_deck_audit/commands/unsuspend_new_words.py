"""Unsuspend never-seen word cards in the vocabulary deck.

The sentence-remedy policy suspended the listening word card of words that
already had sentences.  That is wrong for a brand-new GAP note: the owner has
never seen the word card, so it should be in the new queue.  This operation
suspends nothing and only releases cards with ``queue=-1`` and ``reps=0``;
suspended cards with review history stay suspended.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypedDict

from anki_deck_audit.deck_changes import DeckChanges
from anki_deck_audit.shared.batch import Batch


@dataclass(frozen=True)
class UnsuspendNewWords:
    """The module's operations, one class."""

    lang: str = "ru"

    CARD_CHUNK = 200

    class Manifest(TypedDict):
        applied: str
        deck: str
        released: int
        cards: list[int]
        backups: list[str]

    WORDS_DECK = "_Русский Язык::Аудирование (Слова)"

    @staticmethod
    def unsuspend_new_words(
        *,
        client: Any,
        deck: str = WORDS_DECK,
        dry_run: bool,
        backup_dir: Path,
        manifest: Path | None = None,
    ) -> int:
        """Release never-seen suspended word cards (``queue=-1``, ``reps=0``)."""
        card_ids = client.find_cards(f'deck:"{deck}"')
        cards: list[Any] = [
            card for chunk in Batch.chunks(card_ids, UnsuspendNewWords.CARD_CHUNK) for card in client.cards_info(chunk)
        ]
        candidates = [
            card for card in cards if int(card["ord"]) == 0 and int(card["queue"]) == -1 and int(card["reps"]) == 0
        ]
        print(f"{len(candidates)} never-seen suspended word cards in {deck}")
        for card in candidates[:20]:
            print(f"  {card['fields'].get('Word', {}).get('value', '?')}  card {card['cardId']}")
        if dry_run:
            return 0

        changes = DeckChanges(client)
        backups = changes.backup([deck], backup_dir)
        released = changes.release_new_cards([int(card["cardId"]) for card in candidates])
        manifest = manifest or Path(f"data/applied/{datetime.now(UTC).date().isoformat()}-new-word-unsuspensions.json")
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(
            json.dumps(
                UnsuspendNewWords.Manifest(
                    applied=datetime.now(UTC).date().isoformat(),
                    deck=deck,
                    released=released,
                    cards=[int(card["cardId"]) for card in candidates],
                    backups=[str(path) for path in backups],
                ),
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        print(f"released {released}; manifest: {manifest}")
        return 0
