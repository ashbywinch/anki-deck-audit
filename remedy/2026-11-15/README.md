# Applied 2026-11-15 — low-stability word sentences

This is the 514-word remedy's continuation: active reviewed listening word
cards in `_Русский Язык::Аудирование (Слова)` below 200 days.  It is separate
from the Sentence Mining batch.

## Result

- 927 low-stability notes selected.
- 922 generated sets; 9 manual sets in `../2026-11-15-manual/` (5 replace
  generated problem slots, 4 cover form edge cases); 1 note was already
  full. Every one of the 927 notes now has four examples.
- 927 listening word cards suspended (`queue=-1`).
- 2,701 listening and 2,701 speaking sentence cards created and routed by
  length.
- The слова deck now has 0 new cards, 3,070 active reviewed (all ≥200 d),
  3,126 suspended and 10 buried.
- No active duplicate sentence cards against the preexisting Sentence
  Mining Fronts.

## Applied manifests

| manifest | what it records |
|---|---|
| `2026-11-15-low-words.json` | 922 generated sets applied, 927 word cards suspended |
| `2026-11-15-low-words-manual2.json` | 9 manual/trusted sets applied |
| `2026-11-15-low-words-fixes.json` | malformed headwords fixed (`заня́тие`, `занято́й`) |
| `2026-11-15-quality.json` / `-manual*.json` | Tatoeba corpus replacements and manual fixes; no exact “это” remains |
| `2026-11-15-low-words-collocations*.json` | adjective collocations from the first examples |

## Manual exceptions

The 11 manual sets cover words the generator could not gate:

- `занятие` — malformed headword and a note whose tag/word disagree.
- `том`, `позже`, `влюблённый` — form/lemma edge cases.
- `занято́й`, `захоте́ться`, `ПК`, `любо́й`, `КПРФ` — the generated slot was
  ungrammatical or the headword was an abbreviation/pronoun.

All are marked `trusted`; the apply path still checks length, duplicates and
the English side, but skips the pymorphy form gate.
