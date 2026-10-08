"""Repo self-check: architecture layers via archunitpython.

Absolute patterns derived from the repo root at runtime — `./`-relative
patterns match nothing and make the check pass vacuously
(skill://archunitpython-glob-rules).

Layers (one module each, bottom-up):
  proposal    aki_deck_audit/proposal.py    — stdlib only (model + JSON loader)
  text        aki_deck_audit/morph.py       — stdlib + pymorphy3 only
  io          aki_deck_audit/ankiconnect.py — stdlib only
  data        aki_deck_audit/pull.py        — io, text
  coverage    aki_deck_audit/coverage.py    — data, io, text, proposal
  performance aki_deck_audit/performance.py — coverage, data, io, text
  importing   aki_deck_audit/importing.py   — io, proposal
  output      aki_deck_audit/report.py      — coverage, performance, data, io, text
  cli         aki_deck_audit/__main__.py    — everything below
"""

from __future__ import annotations

from pathlib import Path

from archunitpython import project_layers

ROOT = str(Path(__file__).resolve().parents[2])

PROPOSAL = f"{ROOT}/anki_deck_audit/proposal.py"
TEXT = f"{ROOT}/anki_deck_audit/morph.py"
IO = f"{ROOT}/anki_deck_audit/ankiconnect.py"
DATA = f"{ROOT}/anki_deck_audit/pull.py"
COVERAGE = f"{ROOT}/anki_deck_audit/coverage.py"
PERFORMANCE = f"{ROOT}/anki_deck_audit/performance.py"
IMPORTING = f"{ROOT}/anki_deck_audit/importing.py"
OUTPUT = f"{ROOT}/anki_deck_audit/report.py"
CLI = f"{ROOT}/anki_deck_audit/__main__.py"


def test_architecture_layers() -> None:
    layers = project_layers()
    layers = layers.layer("proposal").defined_by(PROPOSAL)
    layers = layers.layer("text").defined_by(TEXT)
    layers = layers.layer("io").defined_by(IO)
    layers = layers.layer("data").defined_by(DATA)
    layers = layers.layer("coverage").defined_by(COVERAGE)
    layers = layers.layer("performance").defined_by(PERFORMANCE)
    layers = layers.layer("importing").defined_by(IMPORTING)
    layers = layers.layer("output").defined_by(OUTPUT)
    layers = layers.layer("cli").defined_by(CLI)

    layers = layers.where_layer("proposal").may_only_depend_on_layers()
    layers = layers.where_layer("text").may_only_depend_on_layers()
    layers = layers.where_layer("io").may_only_depend_on_layers()
    layers = layers.where_layer("data").may_only_depend_on_layers("io", "text")
    layers = layers.where_layer("coverage").may_only_depend_on_layers("data", "io", "text", "proposal")
    layers = layers.where_layer("performance").may_only_depend_on_layers("coverage", "data", "io", "text")
    layers = layers.where_layer("importing").may_only_depend_on_layers("io", "proposal")
    layers = layers.where_layer("output").may_only_depend_on_layers("coverage", "performance", "data", "io", "text")
    layers = layers.where_layer("cli").may_only_depend_on_layers(
        "proposal", "importing", "output", "coverage", "performance", "data", "io", "text"
    )

    violations = layers.check()
    assert not violations, [str(violation) for violation in violations]