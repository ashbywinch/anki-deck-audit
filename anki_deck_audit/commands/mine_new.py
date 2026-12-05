"""Find vocabulary gaps introduced by newly mined sentences.

The full mining analysis classifies the whole Sentence Mining deck.  This
operation filters that result to candidates whose evidence includes a note
created after a cutoff, so a later batch can be reviewed without re-reading
the whole candidate list.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from anki_deck_audit.dictionary import Dictionary
from anki_deck_audit.mining import KNOWN_DAYS, analyze_mining
from anki_deck_audit.pull import Pull

DEFAULT_MINING_DECK = "_Русский Язык::Аудирование::1.5 Sentence Mining"
DEFAULT_WORDS_DECK = "_Русский Язык::Аудирование (Слова)"
DEFAULT_DICTIONARY = Path("data/dictionary")
DEFAULT_OUT = Path("data/mining-new.json")
DEFAULT_TOP = 40
MS_PER_SECOND = 1000


@dataclass(frozen=True)
class MineNewDeps:
    """The read/analysis seam, injectable for tests."""

    pull: Callable[[Any, str], Any] = lambda client, deck: Pull(client).deck(deck)
    analyze: Callable[..., Any] = analyze_mining
    load: Callable[[Path], Any] = Dictionary.load
    dictionary_factory: Callable[[Any], Any] = lambda data: data


@dataclass(frozen=True)
class MineNewRequest:
    """Everything one mine-new run needs to read, filter and write."""

    since: str | None
    mining_deck: str = DEFAULT_MINING_DECK
    words_deck: str = DEFAULT_WORDS_DECK
    dictionary_dir: Path = DEFAULT_DICTIONARY
    known_days: int = KNOWN_DAYS
    out: Path = DEFAULT_OUT
    top: int = DEFAULT_TOP


def _cutoff_ms(since: str | None) -> int:
    if since is None:
        return 0
    day = datetime.fromisoformat(since).replace(tzinfo=UTC)
    return int(day.timestamp() * MS_PER_SECOND)


def mine_new(client: Any, request: MineNewRequest, deps: MineNewDeps | None = None) -> int:
    """Write the GAP candidates evidenced by notes newer than ``since``."""
    deps = deps or MineNewDeps()
    mining = deps.pull(client, request.mining_deck)
    words = deps.pull(client, request.words_deck)
    dictionary = deps.dictionary_factory(deps.load(request.dictionary_dir))
    analysis = deps.analyze(mining, words, dictionary=dictionary, known_days=request.known_days)
    cutoff = _cutoff_ms(request.since)
    new_ids = {note.id for note in mining.notes if note.id > cutoff}
    selected = [
        candidate
        for candidate in analysis.candidates
        if candidate.classification == "GAP" and any(item.mining_note_id in new_ids for item in candidate.evidence)
    ]
    payload = {
        "source": {
            "mining_deck": request.mining_deck,
            "words_deck": request.words_deck,
            "since": request.since,
            "new_notes": len(new_ids),
        },
        "candidates": [candidate.to_payload() for candidate in selected],
    }
    request.out.parent.mkdir(parents=True, exist_ok=True)
    request.out.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(new_ids)} new mined notes; {len(selected)} GAP candidates -> {request.out}")
    for candidate in selected[: request.top]:
        print(f"  {candidate.lemma:<18} {candidate.tag:<4} {candidate.meaning[:36]:<36} {candidate.best.ru[:52]}")
    return 0
