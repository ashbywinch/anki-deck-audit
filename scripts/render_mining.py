#!/usr/bin/env python3
"""Render the Sentence Mining candidate artifact for human review.

The JSON is the source of truth (``make mining-candidates``); this markdown
is derived output so the owner can approve a scope before anything is
authored or written.  It deliberately prints the full evidence sentence and
the related headword for every row: the whole point is to judge whether the
lemma really is uncovered.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def _state(candidate: dict[str, Any]) -> str:
    if candidate["classification"] == "GAP":
        return "new"
    card = candidate["card"]
    interval = card["interval"]
    return f"{interval}d" if interval is not None else "new"


def _row(candidate: dict[str, Any]) -> str:
    best = candidate["best"]
    related = ", ".join(candidate["related"][:3]) or "—"
    return (
        f"| `{candidate['lemma']}` | {candidate['word']} | {candidate['tag']} | "
        f"{candidate['meaning'] or '—'} | {_state(candidate)} | {related} | "
        f"{best['ru']} |"
    )


def _table(candidates: list[dict[str, Any]], limit: int) -> list[str]:
    lines = [
        "| lemma | word | tag | meaning | state | related | mined sentence |",
        "|---|---|---|---|---|---|---|",
    ]
    for candidate in candidates[:limit]:
        lines.append(_row(candidate))
    if len(candidates) > limit:
        lines.append(f"| … | | | | | | {len(candidates) - limit} more in the JSON |")
    return lines


def render(source: Path, target: Path, *, limit: int = 80) -> Path:
    payload = json.loads(source.read_text(encoding="utf-8"))
    stats = payload["stats"]
    candidates = payload["candidates"]
    weak = [item for item in candidates if item["classification"] == "WEAK"]
    gap = [item for item in candidates if item["classification"] == "GAP"]
    source_info = payload["source"]
    lines = [
        "# Sentence Mining candidates",
        "",
        f"Source: `{source_info['mining_deck']}` classified against "
        f"`{source_info['words_deck']}`; known cutoff **{source_info['known_days']} days**.",
        "",
        "A word is a candidate when it has an exact headword below the cutoff "
        "(**WEAK**) or no exact headword and fewer than two distinct example "
        "sentences on a related headword (**GAP**). One example is not coverage.",
        "",
        "## Counts",
        "",
        "| bucket | count |",
        "|---|---:|",
        f"| mined tokens | {stats['mining_tokens']} |",
        f"| unique content lemmas | {stats['unique_content_lemmas']} |",
        f"| known | {stats['known']} |",
        f"| covered | {stats['covered']} |",
        f"| **candidates** | **{stats['candidates']}** |",
        f"| — WEAK (amend existing note) | {stats['by_classification']['WEAK']} |",
        f"| — GAP (new note) | {stats['by_classification']['GAP']} |",
        f"| WEAK with free example slots | {stats['weak_with_free_slots']} |",
        f"| WEAK already full | {stats['weak_already_full']} |",
        f"| GAP with a related headword | {stats['gap_with_related']} |",
        f"| GAP without a related headword | {stats['gap_without_related']} |",
        f"| single-word notes needing a first sentence | {stats['single_word_notes']} |",
        f"| missing meaning | {stats['missing_meaning']} |",
        f"| missing stress | {stats['missing_stress']} |",
        "",
        "## By part of speech",
        "",
        "| POS | count |",
        "|---|---:|",
        *[f"| {pos} | {count} |" for pos, count in stats["by_pos"].items()],
        "",
        f"## WEAK — existing note below {source_info['known_days']}d (first {limit})",
        "",
        *_table(weak, limit),
        "",
        f"## GAP — no exact headword (first {limit})",
        "",
        *_table(gap, limit),
        "",
        f"Full machine-readable list: `{source}`.",
        "",
    ]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines), encoding="utf-8")
    return target


def main() -> int:
    if len(sys.argv) not in (2, 3, 4):
        raise SystemExit("usage: render_mining.py <candidates.json> [target.md] [limit]")
    source = Path(sys.argv[1])
    target = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("mining/candidates.md")
    limit = int(sys.argv[3]) if len(sys.argv) > 3 else 80
    print(f"rendered {render(source, target, limit=limit)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
