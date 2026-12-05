"""Shared test plumbing: real dictionary data inside a fake filesystem."""

from __future__ import annotations

from pathlib import Path

from pyfakefs.fake_filesystem import FakeFilesystem
from pymorphy3.analyzer import lang_dict_path

from anki_deck_audit.morphology import Morphology

# Resolve the real dictionary path at import time, before a test's fake
# filesystem hides the installed package.
DICT_PATH = Path(lang_dict_path("ru"))


def allow_morphology(fs: FakeFilesystem) -> None:
    """Expose pymorphy3's real Russian dictionary to the fake filesystem."""
    fs.add_real_directory(DICT_PATH, read_only=True)


# Build the analyzer before any test's fake filesystem hides the installed
# dictionary; it keeps the dictionary in memory thereafter.
Morphology.analyzer()
