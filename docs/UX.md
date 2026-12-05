# UX — anki-deck-audit

The product is a CLI producing a report; the UX contract is about the
commands, their output, and their failure modes. `anki-deck-audit --help`
is the command index — the CLI generates it from the Typer commands, so it
cannot drift from the implementation.

## Commands

Run through `uv run anki-deck-audit <command>` in the repo (or the installed
`anki-deck-audit`). The commands group into:

- **Audit**: `pull`, `audit`.
- **Remedy**: `weak-words`, `low-words`, `low-words-apply`,
  `fill-sentences`, `sentences-review`.
- **Mining**: `mine-candidates`, `mine-new`, `mine-author`, `mine-apply`,
  `mine-templates`, `mine-suspend`, `mine-dedupe`, `mine-fix`,
  `mine-verify`, `mine-review`, `mine-by-state`.
- **Example quality**: `audit-examples`, `improve-sentences`,
  `fix-adjectives`, `route-word-deck`, `unsuspend-new-words`,
  `dictionary`, `tatoeba`.
- **Proposals**: `import-proposal`, `proposal`.
- **Sync**: `sync`.

`audit` defaults: roots `_Русский Язык::Грамматика`,
`_Русский Язык::Говорение::Род`, `_Русский Язык::Говорение::1.7 ChatGPT
Grammar`; cache `data/cache.json`; report `reports/audit-<date>.md`.

`weak-words` ranks `_Русский Язык::Аудирование (Слова)` and writes
`data/weak-words.json`. `sentences-review` renders a batch to
`<batch>.md`; `fill-sentences --dry-run` validates it against the live
collection; `fill-sentences --suspend-words` writes it and suspends the
listening word cards.

`low-words` selects the active reviewed word cards with interval below
200 days, authors the missing example slots, and writes a batch under
`remedy/<date>/`; `low-words-apply --dry-run` validates it and
`low-words-apply` patches the notes, routes the new sentence cards, and
suspends every selected listening word card. This is the 514-word remedy's
continuation, separate from Sentence Mining.

`dictionary` downloads the OpenRussian stress/gloss tables into
`data/dictionary/`. `mine-candidates` classifies the listening
`1.5 Sentence Mining` deck against the word deck at the **200-day** known
cutoff and writes `data/mining-candidates.json`;
`mine-new --since <date>` filters that analysis to GAP candidates evidenced
by notes added after the cutoff and writes `data/mining-new.json`. Review
the rows before authoring: drop function-word misparses, relational
adjectives derived from a proper name, and regular aspect partners of an
existing headword unless the mined sentence uses that exact form or a set
expression;
`mine-review` renders the scope review, and `mine-by-state` orders it by
word-card interval. `mine-author` writes the contrast sets,
`mine-apply --dry-run` gates them against the live collection,
`mine-apply` writes and syncs, `mine-suspend` suspends the listening word
cards of the notes the batch amended (add `--include-created` to suspend the
new GAP notes' listening word cards too), `mine-dedupe` suspends any new
sentence card whose text duplicates a preexisting mined card (keeping the
card that carries the review history), and `mine-verify` checks the live
result. `mine-fix` fills missing glosses, deletes non-word notes (typos,
names, expressions), and applies authored field patches through the same
mutation path; its manifest is derived from the fixes filename unless
`--manifest` is given. New GAP notes keep their word card active; amended
weak notes get the Phase 6 treatment (listening word card suspended,
speaking word card left alone).

## What the user sees

- `audit` prints the report path, then one line per deck:
  `name  notes=N  again=P%  gaps=G  thin=T`.
- The report starts with a summary table (deck × profile × notes/cards/
  reviewed/reviews/again%/median/weak share/leeches/gaps/thin), then one
  section per deck: axis tables, missing/thin combos, duplicates,
  weakest cards (≥4 reviews), worst-performing combinations (≥3 reviews).
- A deck with no review history shows `0 reviewed, 0/0 Again` — never a
  misleading perfect score.
- `weak-words` prints `N weak words -> <path>` then one line per word:
  `word  tag  lapses=N  again=P%  free=2,3,4  meaning`. The JSON carries
  the form sheet (every inflected form with its tags) for authoring.
- `mine-candidates` prints the candidate count, the known/weak/covered/gap
  buckets, the POS split, and the top rows; every row names the lemma, the
  tag, the existing card interval or `new`, the gloss, and the mined
  sentence. `mine-new` prints the new-note count and the GAP rows evidenced
  by them. `mine-review` adds the scope buckets (WEAK with free slots, WEAK
  already full, GAP with/without a related headword, missing gloss or
  stress) before the per-row tables.
- `mine-author` prints `authored N sets (G GAP, W WEAK)` plus the findings
  and the already-full count.
- `mine-apply --dry-run` prints `DRY RUN — nothing written: N new notes, M
  updated notes, S duplicate cards suspended` and the templates that differ.
- `mine-apply` prints the same line with `applied`, the per-deck card
  moves, the manifest path, and `normal AnkiWeb sync requested`.
- `mine-verify` prints `verified N created, M updated, S suspended cards,
  F failures`; any failure exits non-zero.
- `audit-examples` prints counts by class (stress, generated filler, exact
  `это`, duplicate RU/EN, tag-vs-paradigm mismatch, length-band mismatch,
  reviewed slots) with samples; it is read-only.
- All sentence templates use `{{tts ru_RU:…}}` at the **top level**; the
  speaking word card uses `{{tts ru_RU:Word}}` instead of the stored
  `Audio` field, so new notes have audio on Android.
- `fill-sentences --dry-run` prints the exact delta —
  `DRY RUN — nothing written: N notes, F fields, C new cards, S word cards
  suspended`, plus the templates it would add and the per-deck card moves.
- A real `fill-sentences` prints the same line with `applied` and the
  manifest path.
- Sentence cards use `{{tts ru_RU:…}}` **at the top level** of the
  template: AnkiDroid does not extract TTS tags nested inside conditional
  sections. On Linux stock Anki has no TTS engine, so install the
  Ankitects gTTS player add-on (391644525) or the new cards are silent;
  Windows, macOS, iOS and AnkiDroid use the OS voices.

## Failure modes (all exit non-zero, stderr message)

| Situation | Message |
|---|---|
| Anki/AnkiConnect not running | `AnkiConnect error: ... Is Anki running with the AnkiConnect add-on installed?` |
| Root matches no deck | lists up to 8 matching deck names |
| Cache lacks a deck | `cache <path> lacks decks: [...]; re-run with --refresh` |
| Sentence set fails the gate | one `FINDING <word> (<note>): <reason>` line per problem, then `N findings, nothing written` |
| Fields wrote but cards did not appear | `expected N new cards, Anki generated M; state recorded in <manifest>` |

## Rules

- Read-only: `pull`, `audit`, `weak-words`, `low-words` (authors files),
  `mine-candidates`, `mine-new`, `mine-review`, `mine-by-state`,
  `sentences-review`, `proposal`, `dictionary`, `tatoeba`, `audit-examples`,
  `mine-verify`.
- Writes (`import-proposal`, `fill-sentences`, `low-words-apply`,
  `mine-apply`, `mine-suspend`, `mine-dedupe`, `mine-fix`, `mine-templates`,
  `route-word-deck`, `unsuspend-new-words`, `sync`) back up first and print
  their manifest; every batch is dry-run before it is applied.
- A sentence batch is applied only after the quality gate passes; findings
  stop the whole batch before anything is written.
- Always print the report/manifest path — the user never guesses where
  output went.
- Cache reuse is the default; `--refresh` is explicit.
