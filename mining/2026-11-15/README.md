# Applied 2026-11-15 — Sentence Mining word cards

This directory is the authored batch, not a snapshot of the live deck.  The
batch was applied on 2026-11-15; the applied records are the manifests under
`data/applied/`:

| manifest | what it records |
|---|---|
| `2026-11-15-canary-mining.json` | 3 GAP + 3 WEAK canary notes |
| `2026-11-15-mining.json` | full batch: 1,220 new notes, 368 amended notes, 2,440 duplicate cards suspended |
| `2026-11-15-mining-manual.json` | the two `trusted` exceptions (`напряг`, `о́стрый`) |
| `2026-11-15-mining-fixes.json` | 77 glosses filled, 13 non-word notes deleted |
| `2026-11-15-mining-templates.json` | top-level TTS templates |
| `2026-11-15-mining-word-suspensions.json` | 367 amended weak notes' listening word cards suspended (one was already suspended) |
| `2026-11-15-mining-word-suspensions-all.json` | 1,207 new GAP listening word cards (the 368 amended ones were already suspended) |
| `2026-11-15-mining-word-suspensions-canary.json` | 3 canary GAP listening word cards |
| `2026-11-15-mining-word-suspensions-manual.json` | `напряг` and `о́стрый` listening word cards |
| `2026-11-15-mining-dedupe.json` | 4 new contrast sentence cards suspended because their text duplicates a preexisting mined card |
| `2026-11-15-mining-quality.json` / `-eto.json` / `-collocations*.json` | Tatoeba + collocation quality pass; no exact “это” remains |
| `2026-11-15-word-deck-routing.json` | 24 sentence cards that field updates left in the word deck moved to sentence decks |
| `2026-11-17-new-word-unsuspensions.json` | 1,211 never-seen GAP word cards released; 1,915 seen cards left suspended |

The live state is verified with:

```bash
make mining-verify FIXES=data/applied/2026-11-15-mining-fixes.json
```

That check covers every created note (except the 13 deleted non-words), every
amended note, all 2,440 suspended duplicate cards, and the TTS templates.

## Why this directory is smaller than the applied batch

`make mining-author` reads the live vocabulary deck.  After the apply, the
1,220 new notes are headwords and the 368 amended notes have no free example
slots, so re-running the authoring command naturally produces a smaller
"what still needs work" batch.  The applied manifests above are the record of
what was written; this directory is the reusable input for a re-run.

## Manual exceptions

`../2026-11-15-manual/` holds the two sets the gate could not author:

- `напряг` — pymorphy3 has no noun paradigm for the colloquial noun.
- `о́стрый` — the existing note has only one free example slot, so the
  adjective's two-shape contrast cannot fit.

Both are marked `trusted`; the apply path still checks length, duplicates and
the English side, but skips the pymorphy form gate.
