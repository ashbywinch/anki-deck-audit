# UX — anki-deck-audit

The product is a CLI producing a report; the UX contract is about the
two commands, their output, and their failure modes.

## Commands

```
python -m anki_deck_audit pull   [--roots R...] [--url U] [--cache C]
python -m anki_deck_audit audit  [--roots R...] [--url U] [--cache C]
                                 [--refresh] [--report P]
python -m anki_deck_audit weak-words [--deck D] [--tag T] [--out P] [--top N]
python -m anki_deck_audit low-words [--max-interval N] [--out DIR] [--limit N]
python -m anki_deck_audit low-words-apply DIR [--dry-run] [--sync]
python -m anki_deck_audit fill-sentences DIR [--dry-run] [--suspend-words]
                                 [--model M] [--listening-deck D]
                                 [--speaking-deck D] [--manifest P]
python -m anki_deck_audit mine-candidates [--mining-deck D] [--words-deck D]
                                 [--dictionary-dir P] [--known-days N]
                                 [--out P] [--top N]
python -m anki_deck_audit mine-author [--candidates P] [--out DIR]
                                 [--classification weak|gap] [--limit N]
python -m anki_deck_audit mine-templates [--dry-run]
python -m anki_deck_audit mine-apply DIR [--dry-run] [--sync]
python -m anki_deck_audit mine-suspend [--manifest P] [--include-created] [--dry-run] [--sync]
python -m anki_deck_audit mine-dedupe [--manifest P] [--dry-run] [--sync]
python -m anki_deck_audit mine-verify MANIFEST [FIXES]
python -m anki_deck_audit mine-fix FIXES [--dry-run]
make route-word-deck [ARGS="--dry-run"]   # move stray sentence cards out of the word deck
make unsuspend-new-words [ARGS="--dry-run"]  # release never-seen suspended word cards
```

`make audit` = `audit` with defaults: roots
`_Русский Язык::Грамматика`, `_Русский Язык::Говорение::Род`,
`_Русский Язык::Говорение::1.7 ChatGPT Grammar`; cache `data/cache.json`;
report `reports/audit-<date>.md`.

`make weak-words` ranks `_Русский Язык::Аудирование (Слова)` and writes
`data/weak-words.json`. `make sentences-review DIR=…` renders the batch to
`DIR.md`; `make sentences-dry DIR=…` validates it against the live
collection; `make sentences-apply DIR=…` writes it and suspends the
listening word cards.

`make low-words` selects the active reviewed word cards with interval below
200 days, authors the missing example slots, and writes a batch under
`remedy/<date>/`; `make low-words-dry DIR=…` validates it and
`make low-words-apply DIR=…` patches the notes, routes the new sentence
cards, and suspends every selected listening word card. This is the
514-word remedy's continuation, separate from Sentence Mining.

`make dictionary` downloads the OpenRussian stress/gloss tables into
`data/dictionary/`. `make mining-candidates` classifies the listening
`1.5 Sentence Mining` deck against the word deck at the **200-day** known
cutoff and writes `data/mining-candidates.json`; `make mining-review
FILE=…` renders the scope review, and `make mining-by-state` orders it by
word-card interval. `make mining-author` writes the contrast sets,
`make mining-dry DIR=…` gates them against the live collection,
`make mining-apply DIR=…` writes and syncs, `make mining-suspend` suspends
the listening word cards of the notes the batch amended (add
`--include-created` to suspend the new GAP notes' listening word cards too),
`make mining-dedupe` suspends any new sentence card whose text duplicates a
preexisting mined card (keeping the card that carries the review history),
and `make mining-verify` checks the live result. `make mining-fix FILE=…` fills
missing glosses and deletes non-word notes (typos, names, expressions)
through the same mutation path. New GAP notes keep their word card active;
amended weak notes get the Phase 6 treatment (listening word card
suspended, speaking word card left alone).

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
  sentence. `mining-review` adds the scope buckets (WEAK with free slots,
  WEAK already full, GAP with/without a related headword, missing gloss or
  stress) before the per-row tables.
- `mining-author` prints `authored N sets (G GAP, W WEAK)` plus the
  findings and the already-full count.
- `mining-dry` prints `DRY RUN — nothing written: N new notes, M updated
  notes, S duplicate cards suspended` and the templates that differ.
- `mining-apply` prints the same line with `applied`, the per-deck card
  moves, the manifest path, and `normal AnkiWeb sync requested`.
- `mining-verify` prints `verified N created, M updated, S suspended
  cards, F failures`; any failure exits non-zero.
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

- `pull`/`audit`/`weak-words` are read-only. `import-proposal` and
  `fill-sentences` are the only write commands, and both back up first.
- A sentence batch is applied only after the quality gate passes; findings
  stop the whole batch before anything is written.
- Always print the report/manifest path — the user never guesses where
  output went.
- Cache reuse is the default; `--refresh` is explicit.