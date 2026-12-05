#!/usr/bin/env python3
"""Replace generated low-word examples with corpus sentences.

The rule is the owner's: no lazy ``это`` sentences, no proper names, no
other content word harder than the target.  Tatoeba supplies the sentences;
the deck's frequency ranks supply the "common word" set.  Where the corpus
has no suitable candidate, the existing non-``это`` sentence is kept; a
generated ``это`` slot is replaced with a simple fallback where possible.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.corpus import TatoebaCorpus, select_diverse
from anki_deck_audit.mining import headword_lemma
from anki_deck_audit.mining_apply import note_fields
from anki_deck_audit.morph import normalized_words, paradigm, strip_stress
from anki_deck_audit.pull import pull_deck_state
from anki_deck_audit.sentences import tag_pos_family

UNRANKED = 10**9
SENTENCES_PER_NOTE = 3
WORDS_DECK = "_Русский Язык::Аудирование (Слова)"
MAX_CANDIDATES = 120
SLOT_ORDINALS = (2, 3, 4)
SLOT_NAMES = ("First", "Second", "Third", "Fourth")
ETO_FORMS = {"это"}


def forms_for(lemma: str, word: str, tag: str = "") -> list[str]:
    forms = {strip_stress(word).lower(), strip_stress(lemma).lower()}
    for form in paradigm(lemma, tag_pos_family(tag)):
        if form.text:
            forms.add(strip_stress(form.text).lower())
    return sorted(forms)


def has_eto(text: str) -> bool:
    return bool(ETO_FORMS & normalized_words(text))


def fallback(word: str, tag: str) -> str:
    word = strip_stress(word)
    if tag in {"nm", "nf", "nn", "n-", "n", "a, n-"}:
        if tag == "n-":
            return f"Мне нравятся {word}."
        return f"Мне нравится {word}."
    if tag == "adv":
        return f"Он говорил {word}."
    return ""


def _common_lemmas(words: Any, max_other_rank: int) -> set[str]:
    frequency: dict[str, int] = {}
    for note in words.notes:
        lemma = headword_lemma(note.text("Word"), note.text("Tag"))
        rank = note.text("Frequency").strip()
        if lemma and rank.isdigit():
            frequency[lemma] = min(frequency.get(lemma, UNRANKED), int(rank))
    return {lemma for lemma, rank in frequency.items() if rank <= max_other_rank}


def _tier(candidates: list[Any], score0: int, common_max: int, *, target_only: bool) -> list[Any]:
    """Candidates whose homograph/other-rank/target-form scores fit one tier."""
    return [
        candidate
        for candidate in candidates
        if candidate.score[0] == score0
        and candidate.score[1] <= common_max
        and (not target_only or candidate.score[2] == 0)
    ]


def _candidate_pool(corpus: TatoebaCorpus, lemma: str, forms: list[str], common: set[str]) -> list[Any]:
    candidates = corpus.candidates(lemma, forms, common, limit=MAX_CANDIDATES)
    # Real-lemma matches first (homograph == 0), then the same tiers again
    # for sentences whose only match is a homograph, as a last resort.
    tiers = (
        _tier(candidates, score0=0, common_max=0, target_only=True),
        _tier(candidates, score0=0, common_max=1, target_only=True),
        _tier(candidates, score0=0, common_max=0, target_only=False),
        _tier(candidates, score0=0, common_max=1, target_only=False),
        _tier(candidates, score0=1, common_max=1, target_only=True),
        _tier(candidates, score0=1, common_max=1, target_only=False),
    )
    return list(dict.fromkeys(candidate for tier in tiers for candidate in tier))


def _patch_slots(
    chosen: list[Any],
    fields: dict[str, str],
    word: str,
    tag: str,
    stats: dict[str, int],
) -> dict[str, str]:
    patch: dict[str, str] = {}
    for index, slot in enumerate(SLOT_ORDINALS):
        exs = f"{SLOT_NAMES[slot - 1]} Exs"
        tra = f"{SLOT_NAMES[slot - 1]} Tra"
        length = f"Length {slot}"
        existing = fields.get(exs, "").strip()
        if index < len(chosen):
            sentence = chosen[index]
            patch[exs] = sentence.ru
            patch[tra] = sentence.en
            patch[length] = str(len(sentence.ru))
            stats["replaced"] += 1
        elif existing and not has_eto(existing):
            continue
        else:
            replacement = fallback(word, tag)
            if replacement:
                patch[exs] = replacement
                patch[tra] = "A simple example."
                patch[length] = str(len(replacement))
                stats["replaced"] += 1
            elif existing:
                stats["eto_left"] += 1
    return patch


@dataclass(frozen=True)
class ImproveRequest:
    """One corpus-replacement run: the selection, corpus, and output."""

    selection_path: Path
    corpus_dir: Path
    out_path: Path
    words_deck: str = WORDS_DECK
    max_other_rank: int = 3000
    limit: int = 0


def improve_sentences(request: ImproveRequest) -> int:
    client = AnkiConnect()
    words = pull_deck_state(client, request.words_deck)
    common = _common_lemmas(words, request.max_other_rank)

    selection = json.loads(request.selection_path.read_text(encoding="utf-8"))["updated"]
    if request.limit:
        selection = selection[: request.limit]
    note_ids = [int(item["note_id"]) for item in selection]
    live = note_fields(client, note_ids)

    print(f"loading corpus from {request.corpus_dir} ...", file=sys.stderr)
    corpus = TatoebaCorpus.load(request.corpus_dir)

    sentences: dict[str, dict[str, str]] = {}
    stats = {"notes": 0, "three": 0, "two": 0, "one": 0, "zero": 0, "replaced": 0, "eto_left": 0}
    for item in selection:
        note_id = int(item["note_id"])
        fields = live.get(note_id)
        if not fields:
            continue
        word = fields.get("Word", item["word"]).strip()
        tag = fields.get("Tag", "").strip()
        forms = forms_for(item["lemma"], word, tag)
        pool = _candidate_pool(corpus, item["lemma"], forms, common)
        chosen = select_diverse(pool, forms, SENTENCES_PER_NOTE)
        stats["notes"] += 1
        stats[{3: "three", 2: "two", 1: "one", 0: "zero"}[len(chosen)]] += 1
        patch = _patch_slots(chosen, fields, word, tag, stats)
        if patch:
            sentences[str(note_id)] = patch

    payload = {"sentences": sentences, "stats": stats, "corpus_dir": str(request.corpus_dir)}
    request.out_path.parent.mkdir(parents=True, exist_ok=True)
    request.out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(
        f"{stats['notes']} notes: 3={stats['three']} 2={stats['two']} "
        f"1={stats['one']} 0={stats['zero']}; replaced {stats['replaced']} slots; "
        f"это left {stats['eto_left']} -> {request.out_path}"
    )
    return 0
