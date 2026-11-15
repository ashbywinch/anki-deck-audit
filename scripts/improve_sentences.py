#!/usr/bin/env python3
"""Replace generated low-word examples with corpus sentences.

The rule is the owner's: no lazy ``это`` sentences, no proper names, no
other content word harder than the target.  Tatoeba supplies the sentences;
the deck's frequency ranks supply the "common word" set.  Where the corpus
has no suitable candidate, the existing non-``это`` sentence is kept; a
generated ``это`` slot is replaced with a simple fallback where possible.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.corpus import TatoebaCorpus, select_diverse
from anki_deck_audit.mining import headword_lemma
from anki_deck_audit.mining_apply import note_fields
from anki_deck_audit.morph import paradigm, strip_stress
from anki_deck_audit.pull import pull_deck_state

WORDS_DECK = "_Русский Язык::Аудирование (Слова)"
SLOT_NAMES = ("First", "Second", "Third", "Fourth")
ETO_FORMS = {"это"}


def forms_for(lemma: str, word: str) -> list[str]:
    forms = {strip_stress(word).lower(), strip_stress(lemma).lower()}
    for form in paradigm(lemma):
        if form.text:
            forms.add(strip_stress(form.text).lower())
    return sorted(forms)


def has_eto(text: str) -> bool:
    return bool(ETO_FORMS & {token.lower().strip(".,!?;:") for token in text.replace("ё", "е").split()})


def fallback(word: str, tag: str) -> str:
    if tag in {"nm", "nf", "nn", "n-", "n", "a, n-"}:
        if tag == "n-":
            return f"Мне нравятся {word}."
        return f"Мне нравится {word}."
    if tag == "adv":
        return f"Он говорил {word}."
    return ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--selection", type=Path, default=Path("remedy/2026-11-15-selection.json"))
    parser.add_argument("--corpus-dir", type=Path, default=Path("data/tatoeba"))
    parser.add_argument("--out", type=Path, default=Path("remedy/2026-11-15-quality.json"))
    parser.add_argument("--words-deck", default=WORDS_DECK)
    parser.add_argument("--max-other-rank", type=int, default=3000)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    client = AnkiConnect()
    words = pull_deck_state(client, args.words_deck)
    frequency: dict[str, int] = {}
    for note in words.notes:
        lemma = headword_lemma(note.text("Word"), note.text("Tag"))
        rank = note.text("Frequency").strip()
        if lemma and rank.isdigit():
            frequency[lemma] = min(frequency.get(lemma, 10**9), int(rank))
    common = {lemma for lemma, rank in frequency.items() if rank <= args.max_other_rank}

    selection = json.loads(args.selection.read_text(encoding="utf-8"))["updated"]
    if args.limit:
        selection = selection[: args.limit]
    note_ids = [int(item["note_id"]) for item in selection]
    live = note_fields(client, note_ids)

    print(f"loading corpus from {args.corpus_dir} ...", file=sys.stderr)
    corpus = TatoebaCorpus.load(args.corpus_dir)

    sentences: dict[str, dict[str, str]] = {}
    stats = {"notes": 0, "three": 0, "two": 0, "one": 0, "zero": 0, "replaced": 0, "eto_left": 0}
    for item in selection:
        note_id = int(item["note_id"])
        fields = live.get(note_id)
        if not fields:
            continue
        word = fields.get("Word", item["word"]).strip()
        tag = fields.get("Tag", "").strip()
        lemma = item["lemma"]
        forms = forms_for(lemma, word)
        candidates = corpus.candidates(lemma, forms, common, limit=120)
        tiers = (
            [c for c in candidates if c.score[0] == 0 and c.score[1] == 0],
            [c for c in candidates if c.score[0] <= 1 and c.score[1] == 0],
            [c for c in candidates if c.score[0] == 0],
            [c for c in candidates if c.score[0] <= 1],
        )
        pool: list = []
        for tier in tiers:
            for candidate in tier:
                if candidate not in pool:
                    pool.append(candidate)
        chosen = select_diverse(pool, forms, 3)
        picked = len(chosen)
        stats["notes"] += 1
        stats[{3: "three", 2: "two", 1: "one", 0: "zero"}[picked]] += 1
        patch: dict[str, str] = {}
        for index, slot in enumerate((2, 3, 4)):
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
        if patch:
            sentences[str(note_id)] = patch

    payload = {"sentences": sentences, "stats": stats, "corpus_dir": str(args.corpus_dir)}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(
        f"{stats['notes']} notes: 3={stats['three']} 2={stats['two']} "
        f"1={stats['one']} 0={stats['zero']}; replaced {stats['replaced']} slots; "
        f"это left {stats['eto_left']} -> {args.out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
