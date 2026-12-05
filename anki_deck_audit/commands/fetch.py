"""Download the large data tables the analysis needs.

Both datasets are file lists under a base URL; the fetch loop is the same
(download missing files, reuse a non-empty cached file).  A `Fetch.Dataset` names
the base URL, the subdirectory/file pairs, and the timeout so the CLI can
expose the two datasets without duplicating the loop.
"""

from __future__ import annotations

import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Fetch:
    """The module's operations, one class."""

    lang: str = "ru"

    @dataclass(frozen=True)
    class Dataset:
        """One downloadable table set: base URL, (subdir, filename) pairs, timeout."""

        base: str
        files: tuple[tuple[str, str], ...]
        timeout: int

    @classmethod
    def dictionary(cls) -> Dataset:
        return cls.Dataset(
            base="https://raw.githubusercontent.com/Badestrand/russian-dictionary/master",
            files=tuple(("", name) for name in ("verbs.csv", "nouns.csv", "adjectives.csv", "others.csv")),
            timeout=120,
        )

    @classmethod
    def tatoeba(cls) -> Dataset:
        return cls.Dataset(
            base="https://downloads.tatoeba.org/exports/per_language",
            files=(
                ("rus", "rus_sentences.tsv.bz2"),
                ("rus", "rus-eng_links.tsv.bz2"),
                ("eng", "eng_sentences.tsv.bz2"),
            ),
            timeout=180,
        )

    @staticmethod
    def fetch(
        target: Path,
        dataset: Any,
        opener: Callable[..., Any] = urllib.request.urlopen,
    ) -> list[Path]:
        """Download every missing table into ``target``; return the written paths."""
        target.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        for subdir, name in dataset.files:
            path = target / name
            if path.exists() and path.stat().st_size > 0:
                print(f"cached   {path}")
                written.append(path)
                continue
            url = f"{dataset.base}/{subdir}/{name}" if subdir else f"{dataset.base}/{name}"
            print(f"fetching {url}")
            with opener(url, dataset.timeout) as response:
                path.write_bytes(response.read())
            written.append(path)
        return written
