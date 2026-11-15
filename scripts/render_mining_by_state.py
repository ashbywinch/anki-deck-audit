#!/usr/bin/env python3
"""Render the candidate artifact ordered by word-card state (days).

WEAK candidates come first, weakest interval first; GAP candidates have no
word card and follow, most-mined first.  The `slots` column says how many
example slots (2–4) are still free on the existing note; `full` means the
514-word batch already filled them.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

BANDS = ((0, 30), (31, 90), (91, 180), (181, 270), (271, 364))


def _weak(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items = [item for item in candidates if item["classification"] == "WEAK"]
    return sorted(items, key=lambda item: (item["card"]["interval"] or -1, item["lemma"]))


def _gap(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items = [item for item in candidates if item["classification"] == "GAP"]
    return sorted(items, key=lambda item: (-len(item["evidence"]), item["lemma"]))


def _slot_label(candidate: dict[str, Any]) -> str:
    return "full" if candidate["free_slots"] == 0 else str(candidate["free_slots"])


def render(source: Path, target: Path) -> Path:
    payload = json.loads(source.read_text(encoding="utf-8"))
    candidates = payload["candidates"]
    weak, gap = _weak(candidates), _gap(candidates)
    lines = [
        "# Sentence Mining candidates ordered by word-card state",
        "",
        "WEAK candidates are ordered by their exact word-card interval, weakest first.",
        "GAP candidates have no word card and are listed after them, most-mined first.",
        "`slots` is the number of empty example slots (2–4) on the existing note;",
        "`full` means the 514-word batch already filled them.",
        "",
        "## State bands (WEAK)",
        "",
        "| interval | count |",
        "|---|---:|",
    ]
    for low, high in BANDS:
        count = sum(1 for item in weak if low <= (item["card"]["interval"] or 0) <= high)
        lines.append(f"| {low}–{high} d | {count} |")
    lines += [
        f"| GAP (no card) | {len(gap)} |",
        "",
        f"**{len(weak)} WEAK + {len(gap)} GAP = {len(candidates)} candidates.**",
        "",
        "## WEAK — weakest first",
        "",
        "| days | lemma | word | tag | slots | meaning | mined sentence |",
        "|---:|---|---|---|---|---|---|",
    ]
    for item in weak:
        lines.append(
            f"| {item['card']['interval']} | `{item['lemma']}` | {item['word']} | "
            f"{item['tag']} | {_slot_label(item)} | {item['meaning'] or '—'} | "
            f"{item['best']['ru']} |"
        )
    lines += [
        "",
        "## GAP — no word card, most-mined first",
        "",
        "| mined | lemma | word | tag | meaning | related | mined sentence |",
        "|---:|---|---|---|---|---|---|",
    ]
    for item in gap:
        related = ", ".join(item["related"][:3]) or "—"
        lines.append(
            f"| {len(item['evidence'])} | `{item['lemma']}` | {item['word']} | "
            f"{item['tag']} | {item['meaning'] or '—'} | {related} | "
            f"{item['best']['ru']} |"
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def main() -> int:
    if len(sys.argv) not in (2, 3):
        raise SystemExit("usage: render_mining_by_state.py <candidates.json> [target.md]")
    source = Path(sys.argv[1])
    target = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("mining/candidates-by-state.md")
    print(f"rendered {render(source, target)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
