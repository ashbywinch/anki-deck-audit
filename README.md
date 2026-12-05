# anki-deck-audit

Audit Anki grammar decks for coverage gaps and weak spots: which
grammar combinations a deck never tests, which it tests exactly once,
which notes repeat, and which cards you keep failing — from AnkiConnect
with pymorphy3. Reads are always safe; every write command backs up,
dry-runs, and verifies.

## Quick start

```bash
make setup                     # venv + deps + git hooks
uv run anki-deck-audit audit   # pull the decks and write the report
# report: reports/audit-<date>.md
```

Requires Anki running with the [AnkiConnect](https://ankiweb.net/shared/info/2055492159)
add-on (localhost:8765). Reuse the cached snapshot with
`uv run anki-deck-audit audit` (no re-pull); force a fresh pull with
`--refresh`.

## Usage

`uv run anki-deck-audit --help` is the command index; each command documents
its own options. Typical entry points:

```bash
# audit
uv run anki-deck-audit audit
uv run anki-deck-audit audit --roots "My Deck" --report out.md --refresh

# vocabulary mining: find gaps introduced by newly mined notes, author,
# dry-run, apply, then suspend the word cards
uv run anki-deck-audit mine-new --since 2026-11-16
uv run anki-deck-audit mine-author --candidates data/mining-new.json --out mining/<date>
uv run anki-deck-audit mine-apply mining/<date> --dry-run
uv run anki-deck-audit mine-apply mining/<date> --sync
uv run anki-deck-audit mine-suspend --manifest data/applied/<batch>-mining.json --include-created --sync

# example quality
uv run anki-deck-audit audit-examples
uv run anki-deck-audit improve-sentences --selection ... --out ...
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