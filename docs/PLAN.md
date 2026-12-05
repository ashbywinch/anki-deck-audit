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
- **Gate**: full `uv run anki-deck-audit audit` on the live collection; report reviewed
  end-to-end.

## Phase 5 — Repo gates

- **Input**: whole repo.
- **Output**: lint + typecheck + 26 tests green; coverage 81%; docs-links
  and architecture-layer self-checks; hooks installed.
- **Gate**: `make setup && make lint && make test` — the CI recipe.

## Phase 6 — Weak-word ranking and sentence remedy

- **Input**: `_Русский Язык::Аудирование (Слова)` — 4,995 `Russian Vocabulary`
  notes whose word cards (ord 0 listening, ord 1 speaking) and sentence
  cards (ords 2–5) live in different decks.
- **Output**: `weak-words` ranks 513 words by word-card lapses/Again-rate
  unioned with the deck's `leech` tag and emits a pymorphy3 form sheet.
  Authored sets fill the empty `Second/Third/Fourth Exs` slots; slots 3–4
  gained the `Listening3/4` + `Speaking3/4` templates with `ru_RU` TTS.
  New listening/speaking cards route to the `1. Short Sentences` decks;
  the listening word card is suspended. Mutations live in `writes.py`;
  `sentences.py` is the pure gate; `remedy.py` orchestrates.
- **Gate**: `tests/unit/test_{writes,words,sentences,remedy}.py`; the first
  live batch (40 worst words, 112 sentences) applied after a one-note
  canary — fields, ords 4–9 in the right decks, TTS placeholder, and
  suspension state all verified against the live collection.

## Phase 10 — Release never-seen word cards

- **Input**: the vocabulary deck's suspended ord-0 cards.
- **Output**: 1,211 new GAP word cards released to the new queue
  (`reps=0`, `queue=0`); 1,915 suspended cards with review history stayed
  suspended.  `unsuspend-new-words` backs up the deck and records a
  manifest; Anki 26.09's AnkiConnect `unsuspend` was unsafe, so the release
  sets the queue directly.
- **Gate**: live check 0 never-seen suspended; `make test` 103 passed;
  normal sync.

## Phase 9 — Example-quality pass

- **Input**: the generated low-word and mining contrast sentences.
- **Output**: Tatoeba corpus replacements (2,163 low-word slots, 3,740
  mining slots), first-example collocations for 229 adjective notes, and
  manual fixes for the last 25 low-word / 15 mining adjective and verb
  cases.  Both batches now have **0 exact “это”** tokens; the low-word
  example `рай` reads “Рай существует?”, “Её душа была в раю.”, “Гавайи
  называют земным раем.” instead of “Это хороший рай.”
- **Gate**: `tests/unit/test_corpus.py`; `make test` 100 passed; live
  checks for exact “это” and sample collocations; normal sync.

## Phase 8 — Low-stability word sentences

- **Input**: active reviewed listening word cards in
  `_Русский Язык::Аудирование (Слова)` with interval < 200 days (927 notes).
- **Output**: 922 generated sets (5 later replaced by manual problem sets),
  4 manual form-edge sets, and 1 already-full note — 927 unique notes; every
  one now has four examples.  The patch created 2,701 listening
  and 2,701 speaking sentence cards (routed by length), and all 927
  listening word cards were suspended.  The слова deck now has 0 new cards,
  3,070 active reviewed (all ≥200 d), 3,126 suspended and 10 buried.
- **Gate**: `make test` (99 passed); `low-words-dry` and `mine-dry` passed;
  a live check confirmed 927/927 notes have four examples and 927/927 ord-0
  cards are suspended; `mine-dedupe` found no active duplicate against the
  Sentence Mining Fronts.  A normal AnkiWeb sync followed.

## Phase 7 — Sentence Mining word gaps

- **Input**: `_Русский Язык::Аудирование::1.5 Sentence Mining` (2,289
  listening notes) and the 4,995-note vocabulary deck; optional OpenRussian
  stress/gloss CSVs.
- **Output**: `data/mining-candidates.json` — every unique content lemma
  that is WEAK (`interval < 200` on its exact word card) or GAP (no exact
  headword; fewer than two distinct related-headword examples). At the
  owner's 200-day cutoff: 1,726 candidates (501 WEAK / 1,225 GAP), 1,017
  known, 11 covered. `uv run anki-deck-audit mine-review` renders the scope document;
  `uv run anki-deck-audit mine-by-state` orders it by interval.
- **Authored**: 1,592 sets (1,224 GAP, 368 WEAK) after the gate; 132 WEAK
  notes were already full from Phase 6; 2 manual `trusted` exceptions
  (`напряг`, `о́стрый`). Applied: 1,220 new notes, 368 amendments, 2,440
  duplicate mined-sentence cards suspended, 1,220 word cards moved to the
  listening word deck and 1,220 to the speaking word deck. `mine-fix` then
  filled 77 missing glosses and deleted 13 non-word notes (typos, names,
  expressions) — 1,207 surviving new notes. `mine-suspend` then suspended
  the listening word cards of the 368 amended weak notes (367 were still
  active) and the 1,211 new GAP listening word cards (plus `о́стрый`); the
  original 514-word remedy's 513 unique ord-0 cards were already all
  suspended. The слова deck now has 0 new listening word cards, 3,997
  active reviewed, 2,199 suspended and 10 buried; 927 active reviewed cards
  still have interval < 200 — old words outside the mining deck, the next
  remediation tranche. `mine-dedupe` then found two contrast sentences
  (`общеизвестно`, `очаровательно`) duplicating preexisting mined cards and
  suspended their four new sentence cards; the preexisting cards retain
  their history (941 d / 4 reps and 122 d / 40 reps).
- **Gate**: `tests/unit/test_{dictionary,mining,mining_author,mining_apply}.py`;
  live counts reproduced by `uv run anki-deck-audit mine-candidates`. The canary (3 GAP +
  3 WEAK) and the full batch were applied after dry-runs; `make
  mining-verify` checked every created note, every updated note, 2,440
  suspended cards, and the TTS templates with 0 failures. A normal AnkiWeb
  sync was requested after the canary, the full batch, and the manual sets.
## Phase 11 — Homograph example sweep

- **Input**: vocabulary notes whose examples matched a homograph surface
  instead of the deck word (`жаль`/`жа́лить`, `забрал`/`забра́ло`,
  `примет`/`приме́та`, `тест`/`те́сто`, `виски`/`висо́к`, `мочи`/`мочь`,
  `мести`/`месть`, `том`/`тот`), plus notes whose examples used the wrong
  lexeme of a homograph lemma (`род`, `течь`, `на́сыпь`, `пропа́сть`,
  `влюблённый`, `желающий`, `учащийся`, `отдыхающий`).
- **Output**: 34 notes corrected — `жа́лить` plus 33 swept notes — with
  translations and `Length` fields updated. Every replaced slot was
  unreviewed; all replacements are ≤39 characters, so the cards stay in
  their short-sentence decks (two pre-existing medium-band mismatches
  became consistent).
- **Code**: the deck tag now selects the homograph lexeme for both the
  candidate form sheet and the sentence gate; a homograph-only corpus match
  ranks last; the target token no longer counts as its own agreement marker.
- **Gate**: `make test` 106 passed (new corpus/morph/sentence regressions);
  live fields match both fix files; normal AnkiWeb sync.

## Phase 12 — Fallback hygiene

- **Input**: 154 examples carrying Tatoeba/fallback stress marks across
  142 notes — mostly ``Мне нравится X`` / ``Он говорил X`` fallbacks that
  embedded the stressed ``Word`` field, plus a few real sentences.
- **Output**: every example is stress-free; 122 rare words with no corpus
  candidate got a hand-written sentence (access, gender and meaning checked
  against the note); the adverb frames and the ``рог`` slot (which held the
  unrelated ``дорог``) were re-authored; duplicate translations were
  separated.  The nominalised adjective duplicates ``пожилое``/``старое``
  were deleted (their ``пожилой``/``старый`` notes remain), ``настроика``
  became ``настро́йка``, and clear gloss defects (``запугивание``,
  ``невыезд``, ``подпитка``, ``отключение``, ``уточнение``,
  ``незначительно``) were corrected; a follow-up re-authored the
  auto-generated slots that still used an old gloss or the typo word.
- **Code**: ``fallback()`` strips the stress it used to copy from ``Word``.
- **Gate**: ``make test`` 106 passed; live re-read shows 0 stress marks,
  142/142 patches applied, both duplicates gone; normal AnkiWeb sync.

## Phase 13 — Generated-filler sweep

- **Input**: 584 auto-generated example slots across 318 notes
  (``У меня нет X``, ``Я вижу X``, ``Мне нравится X``, ``Мы говорим о X``,
  ``Он гордится X``, ``Он говорил X``, ``Я дал это X``).  The corpus has
  no alternative for 519 of them; 281 notes already had 2–3 real examples.
- **Output**: all 584 slots replaced with hand-written sentences, so every
  note keeps four examples.  589 slots were written across 317 notes
  (583 filler slots plus six slots on the two typo notes that needed the
  wrong-word example replaced).  No slot was cleared or suspended.
- **Data fixes**: ``карабль`` → ``кора́бль`` (ship), ``мусорк`` →
  ``мусо́рка`` (bin), and the wrong glosses those notes carried
  (``герметичность``, ``прихватизация``, ``срочник``, ``суперяхта``,
  ``тренд``, ``постоянность``, ``облом``, ``кругосветка``, ``мурашки``,
  ``правду-матка``, ``электростеклоподъёмник``, ``присяжный``).
- **Gate**: ``make test`` 108 passed; live re-read shows 317/317 patches
  applied, 0 generated filler slots, 0 stress marks, no duplicate
  Russian/English in a note, and no card in a length band that disagrees
  with its ``Length N``; normal AnkiWeb sync.

## Phase 14 — CLI is the operational surface

- **Input**: tool operations spread across Makefile targets and standalone
  scripts, so an agent needed the spec to find the sequence.
- **Output**: a Typer CLI (`anki-deck-audit`) with every operational command
  and generated `--help`; command modules under `anki_deck_audit/commands/`;
  the Makefile reduced to build/release/gates; README is the human entry
  point and AGENTS routes agents to `--help`.
- **New commands**: ``mine-new --since`` filters mining candidates to notes
  added after a cutoff; ``audit-examples`` reports stress, generated filler,
  tag-vs-paradigm, band and duplicate defects read-only.
- **Gate**: ``make test`` 120 passed, coverage 80%; ``uv run anki-deck-audit --help``
  lists the commands; live ``mine-new --since 2026-11-16`` returns the 4
  remaining GAPs; ``mine-verify`` reproduces the 18-note batch with 0
  failures.

## Phase 15 — lucidlint gate, no baseline

- **Input**: the repo had no lucidlint install, target, or baseline, so the
  three-LSP standard's gate-findings linter was absent; `make test` was green
  without it. The scaffold also mis-described lucidlint as a pip dev dep.
- **Output**: a pinned release bundle provisioned into gitignored
  `.tools/lucidlint/` by `make install-lucidlint` (version + SHA256 marker);
  `make lucidlint` runs it and is part of `make check`/`make test`. No
  `lucidlint.json` baseline: every finding was fixed, and the remaining
  architecture/record/named-constant policies are documented in
  `.lucidlint.toml` with checkable reasons. The Python conventions section
  (three-LSP, Typer B008 exemption, flat layout, no-baseline gate) is in
  ``docs/coding-standards.md``.
- **Code**: records are named (`EvidenceScore`, `CardState`, `NoteForms`,
  `CorpusScore`, `SurfaceInfo`, `SlotFields`, `WrittenSets`, `MiningPlan`,
  `BatchManifestInput`); the parameter tails became option objects
  (`MineNewRequest`, `ImproveRequest`, `MiningApplyOptions`,
  `RemedyApplyOptions`); feature extractors read one `FeatureInput`; shared
  batching/JSON loading lives in `batch.py`; the mining/remedy passes split
  into named steps.
- **Gate**: ``make test`` 120 passed, coverage 82%, ``make lucidlint`` clean
  (0 fail, 0 warn), pyrefly lock clean.

