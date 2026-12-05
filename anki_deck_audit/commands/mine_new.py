"""Find vocabulary gaps introduced by newly mined sentences.

The full mining analysis classifies the whole Sentence Mining deck.  This
operation filters that result to candidates whose evidence includes a note
created after a cutoff, so a later batch can be reviewed without re-reading
the whole candidate list.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from anki_deck_audit.dictionary import Dictionary, load_dictionary
from anki_deck_audit.mining import KNOWN_DAYS, analyze_mining
from anki_deck_audit.pull import pull_deck_state

DEFAULT_MINING_DECK = "_Русский Язык::Аудирование::1.5 Sentence Mining"
DEFAULT_WORDS_DECK = "_Русский Язык::Аудирование (Слова)"
DEFAULT_DICTIONARY = Path("data/dictionary")


def _cutoff_ms(since: str | None) -> int:
    if since is None:
        return 0
    day = datetime.fromisoformat(since).replace(tzinfo=UTC)
    return int(day.timestamp() * 1000)


def mine_new(
    *,
    client,
    since: str | None,
    mining_deck: str = DEFAULT_MINING_DECK,
    words_deck: str = DEFAULT_WORDS_DECK,
    dictionary_dir: Path = DEFAULT_DICTIONARY,
    known_days: int = KNOWN_DAYS,
    out: Path = Path("data/mining-new.json"),
    top: int = 40,
) -> int:
    """Write the GAP candidates evidenced by notes newer than ``since``."""
    mining = pull_deck_state(client, mining_deck)
    words = pull_deck_state(client, words_deck)
    dictionary = Dictionary(load_dictionary(dictionary_dir))
    analysis = analyze_mining(mining, words, dictionary=dictionary, known_days=known_days)
    cutoff = _cutoff_ms(since)
    new_ids = {note.id for note in mining.notes if note.id > cutoff}
    selected = [
        candidate
        for candidate in analysis.candidates
        if candidate.classification == "GAP"
        and any(item.mining_note_id in new_ids for item in candidate.evidence)
    ]
    payload = {
        "source": {
            "mining_deck": mining_deck,
            "words_deck": words_deck,
            "since": since,
            "new_notes": len(new_ids),
        },
        "candidates": [candidate.to_payload() for candidate in selected],
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(new_ids)} new mined notes; {len(selected)} GAP candidates -> {out}")
    for candidate in selected[:top]:
        print(f"  {candidate.lemma:<18} {candidate.tag:<4} {candidate.meaning[:36]:<36} {candidate.best.ru[:52]}")
    return 0
