"""Proposed card additions — the reviewable unit between generation and import.

Proposals are plain Front/Back cards in JSON under ``proposals/<date>/``
(no tags, no annotations). This module is their model and loader; the
review document is derived output (``anki_deck_audit.commands.render_proposal``), and
a future ``import-proposal`` subcommand will consume the same model.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypedDict


@dataclass(frozen=True)
class Proposal:
    """One deck's proposed cards for a gap."""

    deck: str
    gap: str
    cards: Cards = field(default_factory=lambda: Proposal.Cards())

    @dataclass(frozen=True)
    class Card:
        front: str
        back: str

    class Cards(list["Proposal.Card"]):
        """The proposal's card list."""

    class Proposals(list["Proposal"]):
        """Every proposal in one directory."""

    class Payload(TypedDict):
        deck: str
        gap: str
        cards: list[Any]

    @classmethod
    def from_payload(cls, payload: Payload) -> Proposal:
        """Build from raw JSON; ``str()`` keeps exotic types out of the model."""
        return cls(
            deck=str(payload["deck"]),
            gap=str(payload["gap"]),
            cards=cls.Cards(cls.Card(front=str(item["front"]), back=str(item["back"])) for item in payload["cards"]),
        )

    @classmethod
    def load(cls, dir_path: Path) -> Proposals:
        """Every proposal JSON under ``dir_path``, sorted by filename."""
        return cls.Proposals(
            cls.from_payload(json.loads(path.read_text(encoding="utf-8"))) for path in sorted(dir_path.glob("*.json"))
        )
