#!/usr/bin/env python3
"""Download the Tatoeba Russian–English sentence pair data used for examples.

The three files are ~40 MB and stay in gitignored ``data/tatoeba/``.
"""

from __future__ import annotations

import urllib.request
from pathlib import Path

BASE = "https://downloads.tatoeba.org/exports/per_language"
FILES = (
    ("rus", "rus_sentences.tsv.bz2"),
    ("rus", "rus-eng_links.tsv.bz2"),
    ("eng", "eng_sentences.tsv.bz2"),
)


def fetch(target: Path) -> list[Path]:
    target.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for language, name in FILES:
        path = target / name
        if path.exists() and path.stat().st_size > 0:
            print(f"cached   {path}")
            written.append(path)
            continue
        url = f"{BASE}/{language}/{name}"
        print(f"fetching {url}")
        with urllib.request.urlopen(url, timeout=180) as response:
            path.write_bytes(response.read())
        written.append(path)
    return written
