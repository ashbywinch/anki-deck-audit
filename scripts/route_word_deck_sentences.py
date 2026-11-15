#!/usr/bin/env python3
"""Move sentence cards that landed in the word deck to their sentence decks.

Field updates (``mine-fix``) can create a card for a previously empty slot in
the note's home deck; unlike the apply pass, they do not route it.  This
script finds every non-word card in the vocabulary deck and moves it by its
``Length N`` field, with a backup and a manifest.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.mining_apply import (
    LISTENING_ORDS,
    SPEAKING_ORDS,
    SPEAKING_WORDS_DECK,
    WORDS_DECK,
)
from anki_deck_audit.remedy import sentence_deck
from anki_deck_audit.writes import DeckChanges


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
    by_deck: dict[str, list[int]] = {}
    skipped: list[dict] = []
    for card in cards:
        ordinal = int(card["ord"])
        if ordinal == 0:
            continue
        fields = card["fields"]
        if ordinal == 1:
            by_deck.setdefault(SPEAKING_WORDS_DECK, []).append(int(card["cardId"]))
            continue
        if ordinal in LISTENING_ORDS:
            slot = LISTENING_ORDS[ordinal]
            length = int(fields.get(f"Length {slot}", {}).get("value", "0") or 0)
            deck = sentence_deck(length, listening=True)
        elif ordinal in SPEAKING_ORDS:
            slot = SPEAKING_ORDS[ordinal]
            length = int(fields.get(f"Length {slot}", {}).get("value", "0") or 0)
            deck = sentence_deck(length, listening=False)
        else:
            skipped.append({"card": card["cardId"], "ord": ordinal, "reason": "unknown ordinal"})
            continue
        by_deck.setdefault(deck, []).append(int(card["cardId"]))

    print(f"{sum(len(v) for v in by_deck.values())} cards to move; {len(skipped)} skipped")
    for deck, ids in sorted(by_deck.items()):
        print(f"  {len(ids):4d} -> {deck}")
    if args.dry_run:
        return 0

    changes = DeckChanges(client)
    decks = [args.deck, *by_deck]
    backups = changes.backup(decks, args.backup_dir)
    for deck, ids in by_deck.items():
        changes.move_cards(ids, deck)
    manifest = args.manifest or Path(
        f"data/applied/{datetime.now(UTC).date().isoformat()}-word-deck-routing.json"
    )
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(
        json.dumps(
            {
                "applied": datetime.now(UTC).date().isoformat(),
                "source_deck": args.deck,
                "moved": {deck: len(ids) for deck, ids in by_deck.items()},
                "skipped": skipped,
                "backups": [str(path) for path in backups],
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    print(f"manifest: {manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
