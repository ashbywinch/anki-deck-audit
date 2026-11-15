#!/usr/bin/env python3
"""Download the OpenRussian CSV tables used for stress and glosses.

The tables are too large to commit (about 22 MB).  ``make dictionary``
downloads them into ``data/dictionary/``; ``data/`` is gitignored.  The
analysis resolves stress/glosses into its candidate artifact, so an apply
run does not need the dictionary afterwards.
"""

from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

BASE = "https://raw.githubusercontent.com/Badestrand/russian-dictionary/master"
FILES = ("verbs.csv", "nouns.csv", "adjectives.csv", "others.csv")


def fetch(target: Path) -> list[Path]:
    target.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name in FILES:
        path = target / name
        if path.exists() and path.stat().st_size > 0:
            print(f"cached  {path}")
            written.append(path)
            continue
        url = f"{BASE}/{name}"
        print(f"fetching {url}")
        with urllib.request.urlopen(url, timeout=120) as response:
            path.write_bytes(response.read())
        written.append(path)
    return written


def main() -> int:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/dictionary")
    written = fetch(target)
    print(f"{len(written)} tables in {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
