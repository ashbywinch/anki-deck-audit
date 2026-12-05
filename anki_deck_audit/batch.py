"""Small batching and file helpers shared by the domain modules."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any


def chunks[T](items: Sequence[T], size: int) -> list[list[T]]:
    """Split ``items`` into consecutive lists of at most ``size``."""
    return [list(items[index : index + size]) for index in range(0, len(items), size)]


def load_sets[T](
    dir_path: Path,
    factory: Callable[[dict[str, Any]], T],
    *,
    skip: Callable[[dict[str, Any]], bool] | None = None,
) -> list[T]:
    """Every set in every ``*.json`` under ``dir_path``, sorted by filename.

    A file holds either one set object or a list of them, so a batch can be
    reviewed and applied as one unit.
    """
    sets: list[T] = []
    for path in sorted(dir_path.glob("*.json")):
        payload: Any = json.loads(path.read_text(encoding="utf-8"))
        items = payload if isinstance(payload, list) else [payload]
        sets.extend(factory(item) for item in items if skip is None or not skip(item))
    return sets


def write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write a pretty JSON artifact, creating its parent directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
