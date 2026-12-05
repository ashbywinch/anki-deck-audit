"""``python -m anki_deck_audit`` entry point — delegates to the Typer app."""

from __future__ import annotations

from anki_deck_audit.cli import app

if __name__ == "__main__":
    app()
