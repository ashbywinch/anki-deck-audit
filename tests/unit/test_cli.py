"""The CLI is the operational surface: Typer generates the command index."""

from __future__ import annotations

import re

from typer.testing import CliRunner

from anki_deck_audit.cli import app

# CI renders the help with colour on, and rich styles each option name in
# segments, so a bare `"--manifest" in stdout` fails there and passes on a
# plain local run. Assertions read the rendered text, not its styling.
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def plain(text: str) -> str:
    """The rendered help without escape sequences."""
    return ANSI.sub("", text)


def test_help_lists_the_workflow_commands() -> None:
    result = CliRunner().invoke(app, ["--help"])
    assert result.exit_code == 0
    for command in (
        "audit",
        "mine-new",
        "mine-apply",
        "mine-verify",
        "audit-examples",
        "route-word-deck",
        "unsuspend-new-words",
        "improve-sentences",
    ):
        assert command in plain(result.stdout)


def test_mine_fix_requires_an_input_and_documents_its_manifest() -> None:
    result = CliRunner().invoke(app, ["mine-fix", "--help"])
    assert result.exit_code == 0
    output = plain(result.stdout)
    assert "--manifest" in output
    assert "fixes" in output
