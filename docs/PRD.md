# PRD — anki-deck-audit

## JTBD

When I practice Russian grammar with Anki decks, I want to know exactly
where the deck under-teaches me — untested grammar combinations, one
sentence standing in for a whole pattern, content repeated verbatim — and
which cards I keep failing, so I can fix the deck instead of guessing.

When a vocabulary card keeps failing, I want to replace the word card with
several short, contrasting sentences that show its common forms and make
its gender obvious — not another synonym gloss — so the word is learned in
use.

When I have learned a mined sentence but still cannot recognise the word
inside it, I want a word card for that exact lemma — including the
perfective form the sentence actually uses — so the sentence stops hiding
an unknown word.

## Personas

- **Deck owner** — studies the grammar decks daily (FSRS scheduler), owns
  the notes. Reads the report to decide what to add/fix/delete.
- **Deck curator** — a future maintainer who regenerates decks from source
  material. Uses the same report as an acceptance checklist before
  publishing a grammar deck.

## Scope

In: the Russian grammar decks under a configurable set of deck-name roots,
and the `Russian Vocabulary` word deck used for listening practice.

Out: a markdown report with per-deck axes coverage (gender/number/case/
person/aspect), thin combinations, duplicate texts, review performance,
and — for the vocabulary deck — a ranked list of the words the owner keeps
failing, with a form sheet for authoring. Writes are limited to the
remedy workflow: filling empty example slots on existing vocabulary notes
and suspending their listening word cards.

Out of scope: scheduling analysis beyond the signals AnkiConnect exposes,
non-Russian decks, generating grammar decks from scratch, and any write
that is not backed up, dry-run first, and verified afterwards.

## Constraints

- Anki must be running with the AnkiConnect add-on (localhost HTTP API).
  The audit never touches the collection database directly.
- FSRS is the scheduler; the audit uses scheduler-independent signals
  (Again-rate from the review log, lapse counts, current interval).
- The collection stays local: snapshots are cached as JSON under `data/`,
  reports under `reports/`; nothing is uploaded.
- Writes go only through the mutation module: export `.apkg` backups of the
  affected decks first, dry-run the plan, then verify fields, cards and
  suspension state; the applied manifest is the rollback record.
- Deterministic output: same snapshot → same report text (date stamped).

## Acceptance criteria

- [ ] `uv run anki-deck-audit audit` produces a report without errors on the live collection.
- [ ] Report lists, per deck: expected-but-absent combinations, combos with
      a single source note, duplicated Russian sentences, and the weakest
      reviewed cards with Again-rates.
- [ ] Report names which deck profile (gender/dative/motion/…) applies, or
      says none — never silently skips a deck.
- [ ] A deck with no review history is reported as such, not as "perfect".
- [ ] `weak-words` ranks the vocabulary notes by word-card lapses and
      Again-rate, unions the deck's own `leech` tag, and emits a form sheet
      per word.
- [ ] A sentence set fills only empty example slots; every sentence is
      short, contains a form of the target lemma, and the set contrasts
      forms; noun/adjective sets carry the noun's gender in agreement.
- [ ] `fill-sentences --dry-run` writes nothing; a real run backs up the
      affected decks, moves the new cards into the short-sentence decks,
      suspends the listening word cards, and records a manifest.
- [ ] `mine-candidates` lists every unique WEAK/GAP lemma from the Sentence
      Mining deck, deduplicated, with evidence and classification; a lemma
      with no exact headword is covered only by two distinct examples on a
      related headword. The artifact is reproducible from a live pull.
- [ ] Every candidate ends with exactly one `Russian Vocabulary` note:
      amended in place when the lemma has an existing weak note, created in
      the word deck otherwise; no duplicate notes and no expression cards.
- [ ] Mined-sentence cards that duplicate an existing Basic card are
      suspended deliberately; audio is top-level TTS or stored audio, never
      nested TTS.
- [ ] Amended weak notes' and new GAP notes' listening word cards are
      suspended once their sentences exist (matching the Phase 6 policy);
      the speaking word card stays.  The слова deck has no new listening
      word cards after the batch.
- [ ] Every active reviewed listening word card below the 200-day cutoff
      has four examples and is suspended; the слова deck has no active
      reviewed card below 200 days.
- [ ] Mining writes are backed up, dry-run first, verified, and recorded in
      an applied manifest; a normal sync follows, never a full sync without
      asking.
- [ ] Full suite green: `make setup && make lint && make test`.