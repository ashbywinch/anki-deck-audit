"""Repo self-check: every relative markdown link in AGENTS.md + docs resolves."""

from __future__ import annotations

import re
from pathlib import Path

from pyfakefs.fake_filesystem import FakeFilesystem

ROOT = Path(__file__).resolve().parents[2]
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")

DOC_FILES = [ROOT / "AGENTS.md", *(ROOT / "docs").glob("*.md")]


def test_relative_doc_links_resolve(fs: FakeFilesystem) -> None:
    fs.add_real_directory(ROOT)
    broken: list[str] = []
    for source in DOC_FILES:
        for target in LINK_RE.findall(source.read_text(encoding="utf-8")):
            if target.startswith(("http://", "https://", "skill://", "rule://")) or target.startswith("#"):
                continue
            if "{{" in target or "{%" in target:
                continue
            path = target.split("#")[0]
            resolved = (source.parent / path).resolve()
            if not resolved.exists() or not str(resolved).startswith(str(ROOT)):
                broken.append(f"{source.name} -> {target}")
    assert not broken, "Broken doc links:\n" + "\n".join(broken)
