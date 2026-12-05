"""Small batching and file helpers shared by the domain modules."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any


class Batch:
    """The shared chunking and JSON artifact helpers."""

    class Chunk[T](list[T]):
        """One consecutive slice of a batch."""

    def __init__(self, size: int = 100) -> None:
        self.size: int = size

    @classmethod
    def chunks[T](cls, items: Sequence[T], size: int) -> Iterator[Chunk[T]]:
        """Yield consecutive chunks of at most ``size``."""
        for index in range(0, len(items), size):
            yield cls.Chunk(items[index : index + size])

    @staticmethod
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

    @staticmethod
    def write_json(path: Path, payload: Any) -> None:
        """Write a pretty JSON artifact, creating its parent directory."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
