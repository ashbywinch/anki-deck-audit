# anki-deck-audit

Audit Anki grammar decks for coverage gaps and weak spots: which
grammar combinations a deck never tests, which it tests exactly once,
which notes repeat, and which cards you keep failing — from AnkiConnect
with pymorphy3, read-only.

## Quick start

```bash
make setup          # venv + deps + git hooks
make audit          # pull the Russian grammar decks and write a report
# report: reports/audit-<date>.md
```

Requires Anki running with the [AnkiConnect](https://ankiweb.net/shared/info/2055492159)
add-on (localhost:8765). Reuse the cached snapshot with
`python -m anki_deck_audit audit` (no re-pull); force a fresh pull with
`--refresh`.

## Usage

```bash
python -m anki_deck_audit pull    # fetch snapshots into data/cache.json
python -m anki_deck_audit audit   # analyze cache (or fresh pull) → report
python -m anki_deck_audit audit --roots "My Deck" --report out.md
```

## Docs

| Doc | What it answers |
|---|---|
| [docs/PRD.md](docs/PRD.md) | Why this exists, personas, constraints |
| [docs/TECHSPEC.md](docs/TECHSPEC.md) | Stack, layers, analysis design |
| [docs/PLAN.md](docs/PLAN.md) | Phases and their quality gates |
| [docs/UX.md](docs/UX.md) | CLI contract and failure modes |
| [docs/coding-standards.md](docs/coding-standards.md) | Design principles + toolchain gates |
| [docs/testing-standards.md](docs/testing-standards.md) | What tests must observe |
| [docs/ux-standards.md](docs/ux-standards.md) | UX baseline |
| [docs/documentation-structure.md](docs/documentation-structure.md) | Required doc set |
| [docs/writing-documentation.md](docs/writing-documentation.md) | How docs are written |