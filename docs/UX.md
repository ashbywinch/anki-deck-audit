# UX — anki-deck-audit

The product is a CLI producing a report; the UX contract is about the
two commands, their output, and their failure modes.

## Commands

```
python -m anki_deck_audit pull   [--roots R...] [--url U] [--cache C]
python -m anki_deck_audit audit  [--roots R...] [--url U] [--cache C]
                                 [--refresh] [--report P]
```

`make audit` = `audit` with defaults: roots
`_Русский Язык::Грамматика`, `_Русский Язык::Говорение::Род`,
`_Русский Язык::Говорение::1.7 ChatGPT Grammar`; cache `data/cache.json`;
report `reports/audit-<date>.md`.

## What the user sees

- `audit` prints the report path, then one line per deck:
  `name  notes=N  again=P%  gaps=G  thin=T`.
- The report starts with a summary table (deck × profile × notes/cards/
  reviewed/reviews/again%/median/weak share/leeches/gaps/thin), then one
  section per deck: axis tables, missing/thin combos, duplicates,
  weakest cards (≥4 reviews), worst-performing combinations (≥3 reviews).
- A deck with no review history shows `0 reviewed, 0/0 Again` — never a
  misleading perfect score.

## Failure modes (all exit non-zero, stderr message)

| Situation | Message |
|---|---|
| Anki/AnkiConnect not running | `AnkiConnect error: ... Is Anki running with the AnkiConnect add-on installed?` |
| Root matches no deck | lists up to 8 matching deck names |
| Cache lacks a deck | `cache <path> lacks decks: [...]; re-run with --refresh` |

## Rules

- Never write to Anki; `pull`/`audit` are read-only over the API.
- Always print the report path — the user never guesses where output went.
- Cache reuse is the default; `--refresh` is explicit.