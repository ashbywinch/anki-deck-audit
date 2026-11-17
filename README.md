# anki-deck-audit

Audit Anki grammar decks for coverage gaps and weak spots: which
grammar combinations a deck never tests, which it tests exactly once,
which notes repeat, and which cards you keep failing — from AnkiConnect
with pymorphy3. Reads are always safe; every write command backs up,
dry-runs, and verifies.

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

# weak-word remedy: rank the vocabulary notes, author sentence sets,
# review them, then apply (backed up, gated, verified)
make weak-words                          # → data/weak-words.json
make sentences-review DIR=sentences/<batch>
make sentences-dry    DIR=sentences/<batch>
make sentences-apply  DIR=sentences/<batch>

# low-stability word cards: fill the example slots, then suspend the
# listening word card so the sentences carry the learning load
make low-words                           # → remedy/<date>/
make low-words-dry    DIR=remedy/<date>
make low-words-apply  DIR=remedy/<date>

# example quality: corpus sentences, no lazy "это", simple vocabulary
make tatoeba                             # → data/tatoeba/
make improve-sentences ARGS="--selection ... --out ..."
make fix-adjectives SELECTION=... OUT=... # collocation from the first example
make route-word-deck                     # move stray sentence cards out of the word deck
make unsuspend-new-words                 # release never-seen suspended word cards

# Sentence Mining → word cards: every content word not covered by the
# vocabulary deck, classified against the 200-day known cutoff
make dictionary                          # OpenRussian stress/gloss tables
make mining-candidates                   # → data/mining-candidates.json
make mining-review                       # → mining/candidates.md
make mining-by-state                     # → mining/candidates-by-state.md
make mining-author                       # → mining/<date>/*.json
make mining-dry    DIR=mining/<date>     # gate against the live collection
make mining-apply  DIR=mining/<date>     # write, route cards, sync
make mining-suspend ARGS="--include-created --sync"  # suspend listening word cards of amended + new GAP notes
make mining-dedupe ARGS="--sync"         # suspend new cards duplicating preexisting mined sentences
make mining-verify FILE=data/applied/<date>-mining.json

python -m anki_deck_audit import-proposal proposals/<date>  # add proposed cards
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