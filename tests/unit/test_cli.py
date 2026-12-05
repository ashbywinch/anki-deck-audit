"""The CLI is the operational surface: Typer generates the command index."""

from __future__ import annotations

from typer.testing import CliRunner

from anki_deck_audit.cli import app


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
        assert command in result.stdout


def test_mine_fix_requires_an_input_and_documents_its_manifest() -> None:
    result = CliRunner().invoke(app, ["mine-fix", "--help"])
    assert result.exit_code == 0
    assert "--manifest" in result.stdout
    assert "fixes" in result.stdout
