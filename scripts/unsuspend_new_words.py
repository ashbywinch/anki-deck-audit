#!/usr/bin/env python3
"""Unsuspend never-seen word cards in the vocabulary deck.

The sentence-remedy policy suspended the listening word card of words that
already had sentences.  That is wrong for a brand-new GAP note: the owner has
never seen the word card, so it should be in the new queue.  This script
suspends nothing and only releases cards with ``queue=-1`` and ``reps=0``;
suspended cards with review history stay suspended.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.writes import DeckChanges

WORDS_DECK = "_Русский Язык::Аудирование (Слова)"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--deck", default=WORDS_DECK)
    parser.add_argument("--url", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--backup-dir", type=Path, default=Path(f"data/backups/{datetime.now(UTC).date().isoformat()}"))
    parser.add_argument("--manifest", type=Path, default=None)
    args = parser.parse_args()

    client = AnkiConnect(args.url) if args.url else AnkiConnect()
    card_ids = client.find_cards(f'deck:"{args.deck}"')
    cards: list[dict] = []
    for start in range(0, len(card_ids), 200):
        cards.extend(client.cards_info(card_ids[start : start + 200]))
    candidates = [
        card
        for card in cards
        if int(card["ord"]) == 0 and int(card["queue"]) == -1 and int(card["reps"]) == 0
    ]
    print(f"{len(candidates)} never-seen suspended word cards in {args.deck}")
    for card in candidates[:20]:
        print(f"  {card['fields'].get('Word', {}).get('value', '?')}  card {card['cardId']}")
    if args.dry_run:
        return 0

    changes = DeckChanges(client)
    backups = changes.backup([args.deck], args.backup_dir)
    released = changes.release_new_cards([int(card["cardId"]) for card in candidates])
    manifest = args.manifest or Path(
        f"data/applied/{datetime.now(UTC).date().isoformat()}-new-word-unsuspensions.json"
    )
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(
        json.dumps(
            {
                "applied": datetime.now(UTC).date().isoformat(),
                "deck": args.deck,
                "released": released,
                "cards": [int(card["cardId"]) for card in candidates],
                "backups": [str(path) for path in backups],
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    print(f"released {released}; manifest: {manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
