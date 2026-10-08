#!/usr/bin/env python3
"""Render the proposal review document from proposals/<date>/*.json.

Groups proposal cards by deck name and writes <dir>.md with one table per
deck plus the gap the cards fill. Content stays in the JSONs — the
markdown is derived output.
"""

from __future__ import annotations

import sys
from pathlib import Path

from anki_deck_audit.proposal import Proposal, load_proposals


def _merge_by_deck(proposals: list[Proposal]) -> dict[str, Proposal]:
    merged: dict[str, Proposal] = {}
    for incoming in proposals:
        existing = merged.get(incoming.deck)
        if existing is None:
            merged[incoming.deck] = incoming
        else:
            merged[incoming.deck] = Proposal(
                deck=incoming.deck,
                gap=incoming.gap,
                cards=[*existing.cards, *incoming.cards],
            )
    return merged


def render_dir(proposals_dir: Path) -> Path:
    proposals = load_proposals(proposals_dir)
    if not proposals:
        raise SystemExit(f"no proposals/*.json in {proposals_dir}")
    by_deck = _merge_by_deck(proposals)

    lines = [
        f"# Proposed card additions — {proposals_dir.name}",
        "",
        "English on the front, Russian on the back, no tags, no annotations.",
        "Review before anything is added to Anki.",
        "",
    ]
    total = 0
    for deck, proposal in sorted(by_deck.items()):
        total += len(proposal.cards)
        lines.append(f"## `{deck}`  —  {len(proposal.cards)} cards")
        lines.append("")
        lines.append(proposal.gap)
        lines.append("")
        lines.append("| Front | Back |")
        lines.append("|---|---|")
        for card in proposal.cards:
            lines.append(f"| {card.front} | {card.back} |")
        lines.append("")

    target = proposals_dir.with_suffix(".md")
    body = lines[4:]
    header = [
        lines[0],
        "",
        lines[2],
        lines[3],
        "",
        f"**Total: {total} cards.**",
        "",
    ]
    target.write_text("\n".join(header + body), encoding="utf-8")
    return target


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("usage: render_proposal.py <proposals-dir>")
    root = Path(sys.argv[1])
    rendered = 0
    for proposals_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        target = render_dir(proposals_dir)
        print(f"rendered {target}")
        rendered += 1
    if rendered == 0:
        raise SystemExit(f"no proposal dirs under {root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())