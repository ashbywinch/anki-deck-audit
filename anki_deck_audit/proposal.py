"""Proposed card additions — the reviewable unit between generation and import.

Proposals are plain Front/Back cards in JSON under ``proposals/<date>/``
(no tags, no annotations). This module is their model and loader; the
review document is derived output (``anki_deck_audit.commands.render_proposal``), and a
future ``import-proposal`` subcommand will consume the same model.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ProposalCard:
    front: str
    back: str


@dataclass(frozen=True)
class Proposal:
    deck: str
    gap: str
    cards: list[ProposalCard] = field(default_factory=list)

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> Proposal:
        """Build from raw JSON; ``str()`` keeps exotic types out of the model."""
        return cls(
            deck=str(payload["deck"]),
            gap=str(payload["gap"]),
            cards=[
                ProposalCard(front=str(item["front"]), back=str(item["back"]))
                for item in payload["cards"]
            ],
        )


def load_proposals(dir_path: Path) -> list[Proposal]:
    """Every proposal JSON under ``dir_path``, sorted by filename."""
    return [
        Proposal.from_payload(json.loads(path.read_text(encoding="utf-8")))
        for path in sorted(dir_path.glob("*.json"))
    ]