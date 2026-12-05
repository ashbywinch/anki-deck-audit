"""Derived review documents render from the JSON artifacts."""

from __future__ import annotations

import json
from pathlib import Path

from pyfakefs.fake_filesystem import FakeFilesystem

from anki_deck_audit.commands.render_mining import render as render_mining
from anki_deck_audit.commands.render_mining_by_state import render as render_by_state
from anki_deck_audit.commands.render_proposal import render_dir as render_proposals
from anki_deck_audit.commands.render_sentences import render_dir as render_sentences

CANDIDATE = {
    "lemma": "куст",
    "word": "куст",
    "tag": "nm",
    "meaning": "bush",
    "classification": "GAP",
    "card": {"interval": None},
    "related": ["расти"],
    "best": {"ru": "Куст растёт."},
    "evidence": [{"ru": "Куст растёт."}],
    "free_slots": 4,
}
STATS = {
    "mining_tokens": 10,
    "unique_content_lemmas": 5,
    "known": 2,
    "covered": 1,
    "candidates": 2,
    "by_classification": {"WEAK": 1, "GAP": 1},
    "weak_with_free_slots": 1,
    "weak_already_full": 0,
    "gap_with_related": 1,
    "gap_without_related": 0,
    "single_word_notes": 0,
    "missing_meaning": 0,
    "missing_stress": 0,
    "by_pos": {"NOUN": 1},
}


def write_candidates(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "source": {"mining_deck": "Mining", "words_deck": "Words", "known_days": 200},
                "stats": STATS,
                "candidates": [CANDIDATE],
            }
        ),
        encoding="utf-8",
    )


def test_render_mining_and_by_state(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    source = tmp_path / "candidates.json"
    write_candidates(source)
    target = render_mining(source, tmp_path / "candidates.md", limit=10)
    assert "| `куст` |" in target.read_text(encoding="utf-8")
    state = render_by_state(source, tmp_path / "by-state.md")
    assert "GAP — no word card" in state.read_text(encoding="utf-8")


def test_render_sentences(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    batch = tmp_path / "sentences"
    batch.mkdir()
    (batch / "01.json").write_text(
        json.dumps(
            {
                "note_id": 7,
                "word": "куст",
                "lemma": "куст",
                "sentences": [{"slot": 2, "ru": "Куст растёт.", "en": "The bush grows."}],
            }
        ),
        encoding="utf-8",
    )
    words = tmp_path / "words.json"
    words.write_text(
        json.dumps({"words": [{"note_id": 7, "tag": "nm", "meaning": "bush", "first_example": "Куст."}]}),
        encoding="utf-8",
    )
    target = render_sentences(batch, words)
    text = target.read_text(encoding="utf-8")
    assert "## куст" in text
    assert "The bush grows." in text


def test_render_proposals(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    batch = tmp_path / "proposals"
    batch.mkdir()
    (batch / "01.json").write_text(
        json.dumps(
            {
                "deck": "Deck",
                "gap": "Missing cards",
                "cards": [{"front": "front", "back": "back"}],
            }
        ),
        encoding="utf-8",
    )
    target = render_proposals(batch)
    text = target.read_text(encoding="utf-8")
    assert "## `Deck`" in text
    assert "| front | back |" in text
