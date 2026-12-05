"""Repo self-check: architecture layers via archunitpython.

Absolute patterns derived from the repo root at runtime — `./`-relative
patterns match nothing and make the check pass vacuously
(skill://archunitpython-glob-rules).

Layers (one module each, bottom-up):
  proposal    anki_deck_audit/shared/proposal.py    — stdlib only (model + JSON loader)
  dictionary  anki_deck_audit/dictionary.py  — stdlib only (CSV stress/gloss tables)
  corpus      anki_deck_audit/corpus.py      — text (Tatoeba sentence selection)
  text        anki_deck_audit/morphology.py       — stdlib + pymorphy3 only
  io          anki_deck_audit/ankiconnect.py — stdlib only
  data        anki_deck_audit/pull.py        — io
  coverage    anki_deck_audit/coverage.py    — data, io, text, proposal
  performance anki_deck_audit/performance.py — coverage, data, io, text
  words       anki_deck_audit/words.py       — performance, data
  low_words   anki_deck_audit/low_words.py   — data, dictionary, mining, sentences
  sentences   anki_deck_audit/sentences.py   — text (pure model + gate)
  mining      anki_deck_audit/mining.py      — data, dictionary, text (pure classification)
  mining_author anki_deck_audit/mining_author.py — dictionary, mining, sentences, text
  mining_apply  anki_deck_audit/mining_apply.py  — data, io, mining, mining_author, remedy, sentences, writes
  writes      anki_deck_audit/deck_changes.py — io (the only mutation path)
  importing   anki_deck_audit/importing.py   — io, proposal, writes
  remedy      anki_deck_audit/remedy.py      — io, sentences, writes
  output      anki_deck_audit/report.py      — coverage, performance, data, io, text
  commands    anki_deck_audit/commands/*.py  — operational commands, everything below
  cli         anki_deck_audit/cli.py         — commands + everything below
"""

from __future__ import annotations

from pathlib import Path

from archunitpython import project_layers

ROOT = str(Path(__file__).resolve().parents[2])

PROPOSAL = f"{ROOT}/anki_deck_audit/shared/proposal.py"
DICTIONARY = f"{ROOT}/anki_deck_audit/dictionary.py"
CORPUS = f"{ROOT}/anki_deck_audit/corpus.py"
TEXT = f"{ROOT}/anki_deck_audit/morphology.py"
IO = f"{ROOT}/anki_deck_audit/ankiconnect.py"
DATA = f"{ROOT}/anki_deck_audit/pull.py"
COVERAGE = f"{ROOT}/anki_deck_audit/coverage.py"
PERFORMANCE = f"{ROOT}/anki_deck_audit/performance.py"
WORDS = f"{ROOT}/anki_deck_audit/words.py"
LOW_WORDS = f"{ROOT}/anki_deck_audit/low_words.py"
SENTENCES = f"{ROOT}/anki_deck_audit/sentences.py"
MINING = f"{ROOT}/anki_deck_audit/mining.py"
MINING_AUTHOR = f"{ROOT}/anki_deck_audit/mining_author.py"
MINING_APPLY = f"{ROOT}/anki_deck_audit/mining_apply.py"
WRITES = f"{ROOT}/anki_deck_audit/deck_changes.py"
IMPORTING = f"{ROOT}/anki_deck_audit/importing.py"
REMEDY = f"{ROOT}/anki_deck_audit/remedy.py"
OUTPUT = f"{ROOT}/anki_deck_audit/report.py"
COMMANDS = f"{ROOT}/anki_deck_audit/commands/*.py"
CLI = f"{ROOT}/anki_deck_audit/cli.py"


def test_architecture_layers() -> None:
    layers = project_layers()
    layers = layers.layer("proposal").defined_by(PROPOSAL)
    layers = layers.layer("dictionary").defined_by(DICTIONARY)
    layers = layers.layer("corpus").defined_by(CORPUS)
    layers = layers.layer("text").defined_by(TEXT)
    layers = layers.layer("io").defined_by(IO)
    layers = layers.layer("data").defined_by(DATA)
    layers = layers.layer("coverage").defined_by(COVERAGE)
    layers = layers.layer("performance").defined_by(PERFORMANCE)
    layers = layers.layer("words").defined_by(WORDS)
    layers = layers.layer("low_words").defined_by(LOW_WORDS)
    layers = layers.layer("sentences").defined_by(SENTENCES)
    layers = layers.layer("mining").defined_by(MINING)
    layers = layers.layer("mining_author").defined_by(MINING_AUTHOR)
    layers = layers.layer("mining_apply").defined_by(MINING_APPLY)
    layers = layers.layer("writes").defined_by(WRITES)
    layers = layers.layer("importing").defined_by(IMPORTING)
    layers = layers.layer("remedy").defined_by(REMEDY)
    layers = layers.layer("output").defined_by(OUTPUT)
    layers = layers.layer("commands").defined_by(COMMANDS)
    layers = layers.layer("cli").defined_by(CLI)

    layers = layers.where_layer("proposal").may_only_depend_on_layers()
    layers = layers.where_layer("dictionary").may_only_depend_on_layers()
    layers = layers.where_layer("corpus").may_only_depend_on_layers("text")
    layers = layers.where_layer("text").may_only_depend_on_layers()
    layers = layers.where_layer("io").may_only_depend_on_layers()
    layers = layers.where_layer("data").may_only_depend_on_layers("io")
    layers = layers.where_layer("coverage").may_only_depend_on_layers("data", "io", "text", "proposal")
    layers = layers.where_layer("performance").may_only_depend_on_layers("coverage", "data", "io", "text")
    layers = layers.where_layer("words").may_only_depend_on_layers("performance", "data")
    layers = layers.where_layer("low_words").may_only_depend_on_layers("data", "dictionary", "mining", "sentences")
    layers = layers.where_layer("sentences").may_only_depend_on_layers("text")
    layers = layers.where_layer("mining").may_only_depend_on_layers("data", "dictionary", "text")
    layers = layers.where_layer("mining_author").may_only_depend_on_layers("dictionary", "mining", "sentences", "text")
    layers = layers.where_layer("mining_apply").may_only_depend_on_layers(
        "data", "io", "mining", "mining_author", "remedy", "sentences", "writes"
    )
    layers = layers.where_layer("writes").may_only_depend_on_layers("io")
    layers = layers.where_layer("importing").may_only_depend_on_layers("io", "proposal", "writes")
    layers = layers.where_layer("remedy").may_only_depend_on_layers("io", "sentences", "writes")
    layers = layers.where_layer("output").may_only_depend_on_layers("coverage", "performance", "data", "io", "text")
    layers = layers.where_layer("commands").may_only_depend_on_layers(
        "proposal",
        "dictionary",
        "corpus",
        "text",
        "io",
        "data",
        "coverage",
        "performance",
        "words",
        "low_words",
        "sentences",
        "mining",
        "mining_author",
        "mining_apply",
        "writes",
        "importing",
        "remedy",
        "output",
    )
    layers = layers.where_layer("cli").may_only_depend_on_layers(
        "commands",
        "proposal",
        "dictionary",
        "importing",
        "output",
        "coverage",
        "performance",
        "words",
        "low_words",
        "sentences",
        "mining",
        "mining_author",
        "mining_apply",
        "writes",
        "remedy",
        "data",
        "io",
        "text",
    )

    violations = layers.check()
    assert not violations, [str(violation) for violation in violations]
