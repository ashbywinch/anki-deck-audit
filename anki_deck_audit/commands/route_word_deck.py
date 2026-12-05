"""Move sentence cards that landed in the word deck to their sentence decks.

Field updates (``mine-fix``) can create a card for a previously empty slot in
the note's home deck; unlike the apply pass, they do not route it.  This
operation finds every non-word card in the vocabulary deck and moves it by its
``Length N`` field, with a backup and a manifest.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from anki_deck_audit.mining_apply import (
    LISTENING_ORDS,
    SPEAKING_ORDS,
    SPEAKING_WORDS_DECK,
    WORDS_DECK,
)
from anki_deck_audit.remedy import sentence_deck
from anki_deck_audit.writes import DeckChanges


def route_word_deck(
    *,
    client: Any,
    deck: str = WORDS_DECK,
    dry_run: bool,
    backup_dir: Path,
    manifest: Path | None = None,
) -> int:
    """Move every non-word card out of ``deck`` by its ``Length N`` band."""
    card_ids = client.find_cards(f'deck:"{deck}"')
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
            target = sentence_deck(length, listening=True)
        elif ordinal in SPEAKING_ORDS:
            slot = SPEAKING_ORDS[ordinal]
            length = int(fields.get(f"Length {slot}", {}).get("value", "0") or 0)
            target = sentence_deck(length, listening=False)
        else:
            skipped.append({"card": card["cardId"], "ord": ordinal, "reason": "unknown ordinal"})
            continue
        by_deck.setdefault(target, []).append(int(card["cardId"]))

    print(f"{sum(len(v) for v in by_deck.values())} cards to move; {len(skipped)} skipped")
    for target, ids in sorted(by_deck.items()):
        print(f"  {len(ids):4d} -> {target}")
    if dry_run:
        return 0

    changes = DeckChanges(client)
    decks = [deck, *by_deck]
    backups = changes.backup(decks, backup_dir)
    for target, ids in by_deck.items():
        changes.move_cards(ids, target)
    manifest = manifest or Path(
        f"data/applied/{datetime.now(UTC).date().isoformat()}-word-deck-routing.json"
    )
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(
        json.dumps(
            {
                "applied": datetime.now(UTC).date().isoformat(),
                "source_deck": deck,
                "moved": {target: len(ids) for target, ids in by_deck.items()},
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
