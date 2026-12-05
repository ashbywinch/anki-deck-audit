#!/usr/bin/env python3
"""Check every `uses:` line in .github/workflows: a commit SHA, and an honest comment.

A pinned action looks like this::

    - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1

The long code selects one exact commit; the trailing comment is a claim about which
release that commit is. Nothing verifies the claim, and Dependabot rewrites both
halves. This check reads the claim and compares it with the tag the commit actually
carries, so a wrong label (or a version tag that would move under us) fails here
instead of being merged.

Rules:

- the ref must be a full commit SHA — a tag or branch can be repointed later;
- a comment naming ``vX.Y.Z`` must be true: that tag must point at this commit;
- a commit no release carries may be pinned, but the comment must say ``untagged``
  and this check verifies that claim too, so the exception cannot be faked.

Usage: action_pins.py [root]   (default: this repository's root)
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple


@dataclass(frozen=True)
class ActionPins:
    """One repository's workflow action pins, checked against the tags they claim."""

    root: Path
    resolve: Callable[[str], ActionPins.Tags | None]

    class Tags(dict[str, frozenset[str]]):
        """Commit SHA -> the tags that name it."""

    class Use(NamedTuple):
        """One `uses:` line: where it is, what it points at, what it claims."""

        file: Path
        line: int
        repo: str
        ref: str
        comment: str

    class Finding(NamedTuple):
        """One pin that does not hold, and the fact that makes it wrong."""

        use: ActionPins.Use
        detail: str

    USES = re.compile(r"uses:\s*(?P<repo>[\w.-]+/[\w.-]+)@(?P<ref>[^\s#]+)(?:\s*#\s*(?P<comment>.*))?")
    PINNED = re.compile(r"^[0-9a-f]{40}$")
    VERSION = re.compile(r"\bv\d+(?:\.\d+){0,2}\b")
    UNTAGGED = re.compile(r"\buntagged\b", re.IGNORECASE)
    WORKFLOWS = ".github/workflows/*.y*ml"
    # One name, not a parenthesised tuple: ruff format rewrites the tuple form to
    # 3.14-only syntax, and this tool runs on the CI runner's older python3.
    TAG_ERRORS = (subprocess.SubprocessError, OSError)

    @staticmethod
    def uses_in(text: str, path: Path) -> list[ActionPins.Use]:
        """Every remote action a workflow file references, with its claim."""
        return [
            ActionPins.Use(
                file=path,
                line=number,
                repo=match.group("repo"),
                ref=match.group("ref"),
                comment=(match.group("comment") or "").strip(),
            )
            for number, line in enumerate(text.splitlines(), start=1)
            if (match := ActionPins.USES.search(line))
        ]

    @staticmethod
    def fetch_tags(repo: str) -> ActionPins.Tags | None:
        """Commit SHA -> the tags that name it, or None when the tags cannot be read.

        Annotated tags point at a tag object, not a commit; the ``^{}`` line is the
        peeled commit, so it names the commit while the plain ref names the tag.
        """
        try:
            listing = subprocess.run(
                ["git", "ls-remote", "--tags", f"https://github.com/{repo}"],
                capture_output=True,
                text=True,
                check=True,
                timeout=120,
            ).stdout
        except ActionPins.TAG_ERRORS:
            return None
        direct: dict[str, str] = {}
        peeled: dict[str, str] = {}
        for raw in listing.splitlines():
            parts = raw.split()
            if len(parts) != 2:
                continue
            sha, ref = parts
            name = ref.removeprefix("refs/tags/")
            if name.endswith("^{}"):
                peeled[name.removesuffix("^{}")] = sha
            else:
                direct[name] = sha
        names_by_commit: dict[str, set[str]] = {}
        for name, sha in direct.items():
            names_by_commit.setdefault(peeled.get(name, sha), set()).add(name)
        return ActionPins.Tags({sha: frozenset(names) for sha, names in names_by_commit.items()})

    @staticmethod
    def check_use(use: ActionPins.Use, tags: ActionPins.Tags | None) -> list[str]:
        """What is wrong with one pin, in the reader's terms; empty when it holds."""
        if not ActionPins.PINNED.match(use.ref):
            return [
                f"{use.repo}@{use.ref} is not a commit SHA — a tag or branch can be "
                "repointed later; pin the full 40-character commit Dependabot writes"
            ]
        if tags is None:
            return [f"could not read tags for {use.repo} — cannot verify '{use.comment}'"]
        found = tags.get(use.ref, frozenset())
        claimed = ActionPins.VERSION.search(use.comment)
        if claimed:
            version = claimed.group(0)
            if version in found:
                return []
            where = f"{', '.join(sorted(found))}" if found else "not any tag"
            return [f"comment says {version}, but this commit is {where}"]
        if ActionPins.UNTAGGED.search(use.comment):
            if found:
                return [f"comment calls this commit untagged, but it is {', '.join(sorted(found))}"]
            return []
        detail = "no version comment: name the release this commit is, or say 'untagged'"
        if found:
            detail += f" — this commit is {', '.join(sorted(found))}"
        return [detail]

    def findings(self) -> list[ActionPins.Finding]:
        """Every pin in the repository's workflows that does not hold."""
        uses = [
            use
            for path in sorted(self.root.glob(ActionPins.WORKFLOWS))
            for use in ActionPins.uses_in(path.read_text(encoding="utf-8"), path)
        ]
        resolved = {repo: self.resolve(repo) for repo in {use.repo for use in uses}}
        return [
            ActionPins.Finding(use=use, detail=detail)
            for use in uses
            for detail in ActionPins.check_use(use, resolved[use.repo])
        ]

    def run(self) -> int:
        """Print each broken pin; return the exit status the gate reads."""
        findings = self.findings()
        for finding in findings:
            print(f"{finding.use.file}:{finding.use.line}: {finding.detail}", file=sys.stderr)
        if findings:
            print(f"\n{len(findings)} action pin(s) do not hold", file=sys.stderr)
            return 1
        print("action pins: every uses: line is a commit whose comment is true")
        return 0


if __name__ == "__main__":
    sys.exit(
        ActionPins(
            root=Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd(),
            resolve=ActionPins.fetch_tags,
        ).run()
    )
