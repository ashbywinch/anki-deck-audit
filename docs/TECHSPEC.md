# TECHSPEC — anki-deck-audit

## Technology choices

| Choice | Decision | Why |
|---|---|---|
| Anki access | AnkiConnect add-on HTTP API (v6), localhost:8765 | Sanctioned interface; direct `.anki2` access fights Anki's lock and can corrupt a live collection; AnkiConnect exposes notes/cards/review logs read-only |
| Morphology | `pymorphy3` 2.x (+ built-in dict) | Russian morphological analysis: POS, gender, number, case, tense, aspect, person per token |
| Stress/glosses | OpenRussian CSV tables (`Badestrand/russian-dictionary`, CC BY-SA 4.0), downloaded by `uv run anki-deck-audit dictionary` | The deck carries stress and English glosses; new headwords need both. The tables are ~22 MB and stay in gitignored `data/dictionary/`; analysis resolves them into the candidate artifact |
| Cache | JSON snapshot per leaf deck under `data/` | Review logs are large; pull once, analyze repeatedly (`audit --refresh` to re-pull) |
| Report | Markdown under `reports/` | Diffable, readable in any viewer, greppable |
| Packaging | uv + ruff + pyrefly + pytest per the house Python layer | See `docs/coding-standards.md` |

## Architecture layers

```mermaid
flowchart BT
    text[morphology.py — pymorphy3 tagging + paradigms]
    io[ankiconnect.py — HTTP client]
    data[pull.py — snapshots + JSON cache]
    coverage[coverage.py — deck profiles, axes, gaps]
    performance[performance.py — Again-rates, leeches]
    dictionary[dictionary.py — stress/gloss CSV tables]
    words[words.py — weak-word ranking]
    sentences[sentences.py — sentence sets + quality gate]
    mining[mining.py — Sentence Mining → candidates]
    writes[writes.py — the mutation path]
    importing[importing.py — proposal → notes]
    remedy[remedy.py — apply sentence sets]
    output[report.py — markdown rendering]
    commands[commands/*.py — operational commands]
    cli[cli.py — Typer app]
    text --> coverage
    io --> data
    data --> coverage
    data --> performance
    coverage --> output
    performance --> output
    performance --> words
    data --> words
    text --> sentences
    dictionary --> mining
    data --> mining
    text --> mining
    io --> writes
    writes --> importing
    sentences --> remedy
    writes --> remedy
    output --> commands
    coverage --> performance
    words --> commands
    mining --> commands
    dictionary --> commands
    remedy --> commands
    commands --> cli
```

Enforced by `tests/unit/test_architecture.py` (absolute patterns per
`skill://archunitpython-glob-rules`); allowed dependency sets:

- `morphology.py`, `ankiconnect.py` — stdlib/third-party only (no layers).
- `pull.py` — depends on `ankiconnect`.
- `coverage.py` — `morph` + `pull`.
- `performance.py` — `coverage` + `pull`.
- `words.py` — `performance` + `pull`.
- `dictionary.py` — stdlib only (CSV model + lookup).
- `sentences.py` — `morph` only (pure model + gate; no Anki).
- `mining.py` — `dictionary` + `morph` + `pull` (pure classification; no Anki).
- `writes.py` — `ankiconnect` only (the single mutation surface).
- `importing.py` — `proposal` + `writes`.
- `remedy.py` — `sentences` + `writes`.
- `report.py` — `coverage` + `performance` + `pull`.
- `commands/*.py` — operational commands; everything below.
- `cli.py` — the Typer app; `commands` + everything below.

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

## Remedy workflow

- **Word ranking** (`words.py`): per note, aggregate the word cards (ords 0
  and 1) — lapse count and the Again-rate from the review log. A word is a
  candidate when lapses ≥ 8 or (≥ 20 reviews and Again-rate ≥ 20%). The
  deck's `leech` tag is unioned in because it is the owner's own marking,
  but it travels with the shared deck and is not trusted alone.
- **Empty-slot reuse**: the `Russian Vocabulary` model already defines four
  example slots and renders listening/speaking cards for them. Slots 2–4
  are empty on almost every word; the remedy fills them instead of creating
  a new note type. Slots 3–4 needed the missing `Listening3`/`Speaking3`
  and `Listening4`/`Speaking4` templates, which mirror the existing 2nd-slot
  pair. Audio is `{{tts ru_RU:Field}}`, the same voice tag the word card
  uses. The tag sits at the **top level** of the template, shaped like the
  deck's working `{{Front}}<br/>{{tts ru_RU:Front}}`: AnkiDroid's renderer
  does not extract `{{tts}}` tags nested inside conditional sections, so a
  tag wrapped in `{{#3rd Audio}}…{{^3rd Audio}}` renders with no audio on
  Android even though desktop plays it. Do not wrap it.
  Linux note: stock Anki ships no TTS engine, so `{{tts}}` tags are silent
  until a TTS player add-on is installed (the Ankitects gTTS sample,
  add-on 391644525, registers `ru_RU`). The template needs no
  `voices=` argument in that setup — Anki falls back to the first voice
  with the matching language.
- **Quality gate** (`sentences.py`): each sentence is short (≤ 48 chars,
  ≤ 9 words), contains a form of the target lemma (pymorphy3), and the set
  contrasts at least three distinct form signatures. Nouns need gender
  agreement; common-gender nouns need both masculine and feminine; adjectives
  must contrast gender/number. Duplicate Russian or English text is a
  finding. Nothing is written while a finding stands. The deck tag selects
  the lexeme of a homograph lemma (`мочь` verb vs noun, `том` volume vs
  `тот`, `мести` sweep vs `месть`) for both the form sheet and this gate;
  the target token is never counted as its own agreement marker.
- **Card routing**: new listening cards (ords 4/6/8) go to
  `…::Аудирование::1. Short Sentences`; speaking cards (ords 5/7/9) to
  `…::Говорение::1. Short Sentences`. Cards already in a deck (the older
  slot-2 medium sentences) are never moved.
- **Suspension**: only the listening word card (ord 0) is suspended once
  its sentences exist; the speaking word card stays.

## Sentence Mining analysis

- **Input**: the listening `1.5 Sentence Mining` deck (2,289 notes), the
  `Russian Vocabulary` word deck (4,995 notes, word cards ord 0), and the
  optional OpenRussian dictionary.
- **Headword state**: per lemma, the strongest word card across duplicate
  notes; `interval >= 200` days is known, below is WEAK.
- **Actual lemma**: pymorphy3's best reading, with two corrections.  A
  lowercase name-looking token falls back to its common-noun reading
  (`волков` → `волк`), and a function reading that ties with a content
  reading is treated as the content word (`правда`: PRCL/NOUN).  Ordinal
  numerals (`Anum`), pronominal adjectives (`Apro`), names, and a curated
  function-word list are not vocabulary.
- **Exact headword**: the note must be the same word, not a homograph.
  `дава́й` (particle) lemmatises to `давать`, and `уго́дно` to `угодный`;
  their notes are tagged `part` and are not the verb/adjective, so they are
  not exact headwords.  A function-tagged note is accepted only when its
  surface is the candidate lemma (`пра́вда`).
- **Coverage**: a lemma with no exact headword counts as covered only when
  the actual lemma appears in **two distinct** example sentences on a
  related headword.  Related = dictionary aspect partner (both directions)
  or a same-stem match after stripping one verb prefix.  One example is not
  coverage.
- **Candidates**: unique WEAK + GAP lemmas, deduplicated.  Each carries its
  best mined sentence (a real sentence, then fewest other unknown content
  words, then shortest), all evidence, the related headwords, and the
  dictionary stress/gloss.  The artifact is
  `data/mining-candidates.json`; `uv run anki-deck-audit mine-review` renders the review
  list.
- **Expression rule**: a sentence with no single-word candidate is skipped;
  no expression cards are generated.
- **Write policy**: candidate analysis is read-only.  Authored sets are
  applied separately (backup, dry-run, manifest, verify), and a mined
  sentence that already has a Basic card gets its duplicate vocabulary
  sentence cards suspended rather than left active.
- **Authoring** (`mining_author.py`): forms come from the OpenRussian
  dictionary first and pymorphy3's paradigm second.  Branch selection follows
  the deck tag (`a, n-` is an adjective, not the noun pymorphy guessed), and
  gender follows the tag (`nm`/`nf`/`nn`) before pymorphy.  Templates are
  short and grammatical: nouns use nominative gender agreement, genitive,
  accusative and prepositional; verbs use past masculine/feminine/plural
  (transitive verbs take `это`); adjectives use short forms or nominative
  masculine/feminine/neuter; adverbs use three contexts; common-gender nouns
  use both masculine and feminine agreement.  Every candidate is run through
  the Phase 6 gate.  A handful of words pymorphy cannot parse (`напряг`) or
  a one-slot adjective amendment (`о́стрый`) are marked `trusted`; those sets
  still get the length/duplicate/English checks but not the form gate.
- **Applying** (`mining_apply.py`): the eight sentence templates and the
  speaking word card are top-level TTS (no stored-audio fallback, no nested
  `{{tts}}`).  New notes set the model's first field `Frequency` to `"0"`
  (Anki refuses an empty first field) and carry the mined sentence as
  `First Exs`.  AnkiConnect creates every card of a new note in `Default`,
  so ord 0 is moved to the listening word deck, ord 1 to the speaking word
  deck, ords 2/3 to the slot-1 sentence decks and suspended (the mined
  sentence already has a Basic card), and ords 4–9 to the length-graded
  sentence decks.  WEAK notes are patched in place; only their new cards are
  routed.  `mine-fix` fills missing glosses and deletes non-word notes
  (typos, names, expressions) through `DeckChanges.delete_notes`.
- **Suspension**: `mine-suspend` reads the apply manifest's `updated`
  notes and suspends their listening word cards (ord 0), matching the Phase
  6 policy; the speaking word card stays.  `--include-created` applies the
  same rule to the new GAP notes, because their sentences are now the
  learning vehicle too.  After the 2026-11-15 batch the слова deck has
  **0 new listening word cards**, 3,997 active reviewed, 2,199 suspended and
  10 buried; 927 of the active reviewed cards still have interval < 200
  (old words outside the mining deck).  The original 514-word remedy's 513
  unique ord-0 cards were already all suspended; 1,211 new GAP listening
  word cards plus `о́стрый` were suspended in the follow-up pass.
- **Sentence-history dedupe**: a new GAP note's `First Exs` is the mined
  sentence, so its ord 2/3 sentence cards duplicate the preexisting Basic
  card and are suspended.  `mine-dedupe` extends the same rule to the
  contrast slots (ords 4–9): any new sentence whose normalized text matches
  a preexisting `1.5 Sentence Mining` Front is suspended, leaving the
  original card (and its review history) as the single active card.  The
  first pass found two such contrast sentences (`общеизвестно`,
  `очаровательно`) and suspended their four cards.
- **New-word release**: suspended word cards with `reps=0` are new cards the
  owner has never seen; `unsuspend-new-words` releases exactly those
  (`queue=0`) and leaves suspended cards with review history alone.  Anki
  26.09's AnkiConnect `unsuspend` calls the obsolete `requireReset()` and can
  leave the collection locked, so the release uses
  `setSpecificValueOfCard(queue=0)`.  On 2026-11-17 this released 1,211 new
  GAP word cards; 1,915 seen cards stayed suspended.
- **Safety**: backups, `--dry-run`, an applied manifest, post-write
  verification (`anki-deck-audit mine-verify`) and a normal AnkiWeb sync.  The
  sync is never forced into a full sync; a full-sync error stops and asks.

## Low-stability word remedy

This is the 514-word remedy's continuation and has nothing to do with the
Sentence Mining deck.  Selection is a live word-deck query: listening word
card (ord 0) active, `reps > 0`, `interval < 200` days.  On 2026-11-15 that
was 927 notes: 851 had one example, 73 had two, 2 had three and 1 was full.

`low_words.py` turns each selected note into the same `Candidate` shape the
mining author uses, so the dictionary/pymorphy form sheet, the template
pool and the sentence gate are shared.  Function-tagged words (adverbs,
particles, prepositions, conjunctions, numerals, pronouns) use invariant
templates; plural-only nouns are marked invariant so the gate does not ask
for gender.  922 sets were generated; 5 manual `trusted` sets then replaced the
generated sets for the words whose slots were ungrammatical (`занято́й`,
`захоте́ться`, `ПК`, `любо́й`, `КПРФ`), and 4 more cover the form edge
cases (`занятие`, `том`, `позже`, `влюблённый`); 1 note was already full.

`low-words-apply` patches the fields, routes the new sentence cards by
length, and suspends every selected listening word card.  Result: all 927
notes have four examples, all 927 ord-0 cards are at `queue=-1`, and the
слова deck has **0 active reviewed cards below 200 days** (3,070 active
reviewed at ≥200 days, 3,126 suspended, 10 buried, 0 new).  A duplicate
scan against the preexisting Sentence Mining Fronts found no active
duplicate sentence cards.

## Example-quality pass

The first generated batches used templates; “Это хороший рай” was the
owner's example of why that fails.  The quality pass replaces them with
human-written Tatoeba sentences (`corpus.py`):

- short (≤48 chars/9 words), English translation present;
- no exact ``это`` token;
- no other content word outside the deck's top-3,000 frequency set;
- proper names are penalised (used only when no name-free candidate exists);
- a homograph-only match ranks last: ``жаль`` is the predicative (“a
  pity”), not the imperative of ``жа́лить``, so the corpus prefers a real
  sting sentence even when it carries one harder word.
- the tag-selected paradigm supplies the candidate forms, so a verb note
  never pulls a noun homograph (``мочь``/``моча``, ``мести``/``месть``,
  ``том``/``тот``).  Nominalised participles (``желающий``, ``учащийся``,
  ``отдыхающий``) lemmatise to their verb and are authored manually.

`improve-sentences` writes a `sentences` patch; `mine-fix` applies it in
place.  A field update that fills a formerly empty slot creates a card in
the note's home deck; `route-word-deck` moves any such sentence card (and
any ord-1 word card) out of the vocabulary deck by its `Length N` field.  It replaced 2,163 low-word slots and 3,740 mining slots.  For rare
relational adjectives the corpus has nothing, so
`fix_adjective_collocations.py` takes the noun from the existing first
example and generates nominative/genitive/prepositional variants of that
same collocation (антенный провод, белковый порошок, номерной знак,
затяжной дождь, ракетный двигатель).  The last 232 exact-``это`` mining
slots were rewritten to concrete objects or need-frames.  The last
fallback frames had embedded the stressed ``Word`` field
(``Мне нравится струя́``): the fallback now strips the stress, the 154
marked slots are clean, and the 122 rare words with no corpus candidate
were re-authored by hand; clear gloss/typo defects in that batch and the
nominalised duplicates ``пожилое``/``старое`` were corrected.  The last
584 auto-generated filler slots (318 notes) were then replaced with
hand-written sentences — no note keeps ``У меня нет X`` / ``Я вижу X``
filler; the two typo headwords ``карабль``/``мусорк`` became
``кора́бль``/``мусо́рка`` and their wrong glosses were fixed.  Final check:
**0 exact ``это`` tokens in both batches**, **0 generated filler slots**,
and the low-word notes keep four examples with suspended listening word
cards.

## Key decisions

- **Reads are the default; writes have one door.** `ankiconnect.py` exposes
  the actions, and every mutation goes through `writes.DeckChanges`: export
  backups, gate with `canAddNotes`, patch fields, add templates, move cards,
  suspend. `sentences.py` never touches Anki.
- **Write runs are reversible and verifiable**: `--dry-run` writes nothing;
  a real run exports `.apkg` backups of both sentence decks, checks that
  every expected card was generated after the field update, and records an
  applied manifest under `data/applied/`.
- **Profile absence is visible**: a deck with no matching profile renders
  "no axis analysis" rather than empty tables.
- **Cache invalidation**: snapshots carry no schema version; a changed
  extractor only needs `--refresh` when fields/notes change, never for
  analysis changes (extractors run on the cached notes).
- **Deterministic tests**: morph/coverage/performance tests use fixture
  notes; the client test runs a real local HTTP server; no wall-clock or
  network dependency.