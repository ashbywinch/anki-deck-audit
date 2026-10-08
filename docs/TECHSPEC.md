# TECHSPEC — anki-deck-audit

## Technology choices

| Choice | Decision | Why |
|---|---|---|
| Anki access | AnkiConnect add-on HTTP API (v6), localhost:8765 | Sanctioned interface; direct `.anki2` access fights Anki's lock and can corrupt a live collection; AnkiConnect exposes notes/cards/review logs read-only |
| Morphology | `pymorphy3` 2.x (+ built-in dict) | Russian morphological analysis: POS, gender, number, case, tense, aspect, person per token |
| Cache | JSON snapshot per leaf deck under `data/` | Review logs are large; pull once, analyze repeatedly (`audit --refresh` to re-pull) |
| Report | Markdown under `reports/` | Diffable, readable in any viewer, greppable |
| Packaging | uv + ruff + pyrefly + pytest per the house Python layer | See `docs/coding-standards.md` |

## Architecture layers

```mermaid
flowchart BT
    text[morph.py — pymorphy3 tagging]
    io[ankiconnect.py — HTTP client]
    data[pull.py — snapshots + JSON cache]
    coverage[coverage.py — deck profiles, axes, gaps]
    performance[performance.py — Again-rates, leeches]
    output[report.py — markdown rendering]
    cli[__main__.py — argparse CLI]
    text --> coverage
    io --> data
    data --> coverage
    data --> performance
    coverage --> output
    performance --> output
    output --> cli
    coverage --> performance
```

Enforced by `tests/unit/test_architecture.py` (absolute patterns per
`skill://archunitpython-glob-rules`); allowed dependency sets:

- `morph.py`, `ankiconnect.py` — stdlib/third-party only (no layers).
- `pull.py` — `morph`-free; depends on `ankiconnect`.
- `coverage.py` — `morph` + `pull`.
- `performance.py` — `coverage` + `pull`.
- `report.py` — `coverage` + `performance` + `pull`.
- `__main__.py` — everything below.

## Analysis design

- **Profiles** (`coverage.PROFILES`): each grammar deck type maps to an
  extractor keyed by deck-name substring. Extracted per note:
  `(axis, combination, lemma)`. A combination is `gender/number`,
  `person/number`, `verb->case`, `prep/case`, `pair::aspect`, etc.
- **Russian-side detection**: each note contributes whichever field holds
  Cyrillic — motion notes mix Front/Back directions.
- **Ambiguities**: feminine dative adjectives are homographs of genitive —
  the head noun's dative case disambiguates (adjacency). Pluralia tantum
  nouns (`джунгли`) carry no gender; the number field classifies them.
  Tokens pymorphy3 cannot POS-tag surface as the `unparsed` axis.
- **Coverage signals** per deck: axis combo counts, expected-but-absent
  combos, combos with exactly one note, lemmas appearing in one combo,
  duplicate Russian back-texts.
- **Performance signals** (FSRS-aware): Again-rate from the raw review
  log per card; leech = `lapses >= 8` or (≥4 reviews and Again-rate ≥ 0.3);
  weak cards listed with interval; combo-level outcomes aggregate the
  cards of their notes. AnkiConnect exposes no FSRS stability/difficulty —
  stated in the report header.

## Key decisions

- **Read-only, always.** No AnkiConnect write actions exist in the client.
- **Profile absence is visible**: a deck with no matching profile renders
  "no axis analysis" rather than empty tables.
- **Cache invalidation**: snapshots carry no schema version; a changed
  extractor only needs `--refresh` when fields/notes change, never for
  analysis changes (extractors run on the cached notes).
- **Deterministic tests**: morph/coverage/performance tests use fixture
  notes; the client test runs a real local HTTP server; no wall-clock or
  network dependency.