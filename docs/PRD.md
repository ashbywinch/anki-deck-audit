# PRD — anki-deck-audit

## JTBD

When I practice Russian grammar with Anki decks, I want to know exactly
where the deck under-teaches me — untested grammar combinations, one
sentence standing in for a whole pattern, content repeated verbatim — and
which cards I keep failing, so I can fix the deck instead of guessing.

## Personas

- **Deck owner** — studies the grammar decks daily (FSRS scheduler), owns
  the notes. Reads the report to decide what to add/fix/delete.
- **Deck curator** — a future maintainer who regenerates decks from source
  material. Uses the same report as an acceptance checklist before
  publishing a grammar deck.

## Scope

In: the Russian grammar decks under a configurable set of deck-name roots.
Out: a markdown report with per-deck axes coverage (gender/number/case/
person/aspect), thin combinations, duplicate texts, and review
performance. Read-only on Anki.

Out of scope: writing to Anki, scheduling analysis beyond the signals
AnkiConnect exposes, non-Russian decks, deck generation.

## Constraints

- Anki must be running with the AnkiConnect add-on (localhost HTTP API).
  The audit never touches the collection database directly.
- FSRS is the scheduler; the audit uses scheduler-independent signals
  (Again-rate from the review log, lapse counts, current interval).
- The collection stays local: snapshots are cached as JSON under `data/`,
  reports under `reports/`; nothing is uploaded.
- Deterministic output: same snapshot → same report text (date stamped).

## Acceptance criteria

- [ ] `make audit` produces a report without errors on the live collection.
- [ ] Report lists, per deck: expected-but-absent combinations, combos with
      a single source note, duplicated Russian sentences, and the weakest
      reviewed cards with Again-rates.
- [ ] Report names which deck profile (gender/dative/motion/…) applies, or
      says none — never silently skips a deck.
- [ ] A deck with no review history is reported as such, not as "perfect".
- [ ] Full suite green: `make setup && make lint && make test`.