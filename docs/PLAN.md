# PLAN — anki-deck-audit

Phases as delivered, each with inputs, outputs, and the quality gate that
proved it. No later phase depends on a later one.

## Phase 1 — Snapshot pull + cache

- **Input**: AnkiConnect leaf decks under the configured roots.
- **Output**: `DeckSnapshot` (notes, cards, full review logs) saved to the
  JSON cache.
- **Gate**: `tests/unit/test_pull.py` (deck expansion, cache round-trip);
  live pull of the Russian decks took ~5 s.

## Phase 2 — Morphology and coverage profiles

- **Input**: Russian side of each note; per-deck profile (gender, dative,
  motion, future, reflexive, cases, prepositions, aspect, conditional,
  position).
- **Output**: axis×combination counts, expected-but-absent combos, thin
  combos, single-combo lemmas, duplicate back-texts.
- **Gate**: `tests/unit/test_morph.py` + `test_coverage.py`; smoke run on
  the live collection exposed the mixed-direction motion notes and the
  dative-homograph issue, both fixed in this phase.

## Phase 3 — Performance analysis

- **Input**: snapshots (card state + review log).
- **Output**: per-card Again-rate/lapses/interval, leech flags, deck
  summaries, per-combination outcomes.
- **Gate**: `tests/unit/test_performance.py`.

## Phase 4 — Report rendering and CLI

- **Input**: coverages + performance per deck.
- **Output**: `reports/audit-<date>.md`; `pull`/`audit` subcommands with
  fail-fast errors (Anki down, unknown roots, stale cache).
- **Gate**: full `make audit` on the live collection; report reviewed
  end-to-end.

## Phase 5 — Repo gates

- **Input**: whole repo.
- **Output**: lint + typecheck + 26 tests green; coverage 81%; docs-links
  and architecture-layer self-checks; hooks installed.
- **Gate**: `make setup && make lint && make test` — the CI recipe.