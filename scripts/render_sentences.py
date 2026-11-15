#!/usr/bin/env python3
"""Render the sentence-set review document from a proposals/<date> directory.

The JSON files are the source of truth; this markdown is derived output so a
batch can be read (and rejected) before anything reaches Anki. Vocabulary
context comes from ``data/weak-words.json`` when that analysis exists.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from anki_deck_audit.sentences import load_sentence_sets


def _word_context(path: Path) -> dict[int, dict[str, object]]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {int(item["note_id"]): item for item in payload["words"]}


def render_dir(sentences_dir: Path, words_path: Path) -> Path:
    sets = load_sentence_sets(sentences_dir)
    if not sets:
        raise SystemExit(f"no sentence-set JSON in {sentences_dir}")
    context = _word_context(words_path)

    lines = [
        f"# Remedial sentences — {sentences_dir.name}",
        "",
        "Three short sentences per weak word, filling the empty example slots of",
        "the existing `Russian Vocabulary` note. Listening cards (ord 4/6/8) go to",
        "`…::Аудирование::1. Short Sentences`; speaking cards (ord 5/7/9) to",
        "`…::Говорение::1. Short Sentences`. Audio is Anki TTS (`ru_RU`) at the",
        "top level of the template — AnkiDroid does not extract TTS tags nested",
        "in conditional sections. On Linux also install the gTTS player add-on",
        "(391644525); stock Anki ships no TTS engine there.",
        "",
        f"**{len(sets)} words, {sum(len(item.sentences) for item in sets)} sentences.**",
        "",
    ]
    for sentence_set in sorted(sets, key=lambda item: item.word):
        details = context.get(sentence_set.note_id, {})
        tag = details.get("tag", "")
        meaning = details.get("meaning", "")
        heading = f"## {sentence_set.word}"
        if tag or meaning:
            heading += f"  —  {tag} {meaning}".rstrip()
        lines.extend(
            [
                heading,
                "",
                f"note `{sentence_set.note_id}`"
                + (f" · first example: {details['first_example']}" if details.get("first_example") else ""),
                "",
                "| slot | Russian | English | chars |",
                "|---|---|---|---|",
            ]
        )
        for sentence in sentence_set.sentences:
            lines.append(f"| {sentence.slot} | {sentence.ru} | {sentence.en} | {len(sentence.ru)} |")
        lines.append("")

    target = sentences_dir.with_suffix(".md")
    target.write_text("\n".join(lines), encoding="utf-8")
    return target


def main() -> int:
    if len(sys.argv) not in (2, 3):
        raise SystemExit("usage: render_sentences.py <sentences-dir> [weak-words.json]")
    sentences_dir = Path(sys.argv[1])
    words_path = Path(sys.argv[2]) if len(sys.argv) == 3 else Path("data/weak-words.json")
    target = render_dir(sentences_dir, words_path)
    print(f"rendered {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
