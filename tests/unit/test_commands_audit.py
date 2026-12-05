"""The example audit reports each defect class from a fake collection."""

from __future__ import annotations

from typing import cast

from anki_deck_audit.commands.audit_examples import AuditExamples
from anki_deck_audit.remedy import Remedy

SHORT = Remedy.sentence_deck(20, listening=True)


def note(note_id: int, **fields: str) -> dict:
    return {
        "noteId": note_id,
        "fields": {name: {"value": value} for name, value in fields.items()},
    }


class FakeClient:
    def find_notes(self, query: str) -> list[int]:
        return [1, 2]

    def notes_info(self, ids: list[int]) -> list[dict]:
        return [
            note(
                1,
                Word="куст",
                Tag="nm",
                Meaning="bush",
                **{
                    "First Exs": "Куст растёт.",
                    "Second Exs": "Я вижу куст.",
                    "Second Tra": "I see the bush.",
                    "Length 2": "13",
                },
            ),
            note(
                2,
                Word="мочь",
                Tag="v",
                Meaning="be able",
                **{
                    "First Exs": "О́н может.",
                    "Length 1": "9",
                    "Second Exs": "Он может петь.",
                    "Second Tra": "He can sing.",
                    "Length 2": "14",
                },
            ),
        ]

    def find_cards(self, query: str) -> list[int]:
        return [10, 11, 20]

    def cards_info(self, ids: list[int]) -> list[dict]:
        return [
            {"cardId": 10, "note": 1, "ord": 4, "deckName": SHORT, "reps": 2},
            {"cardId": 11, "note": 1, "ord": 5, "deckName": SHORT, "reps": 0},
            {"cardId": 20, "note": 2, "ord": 4, "deckName": "wrong deck", "reps": 0},
        ]


def test_audit_reports_each_class() -> None:
    report = AuditExamples.audit_examples(client=FakeClient(), sample=5)
    counts = cast(dict[str, int], report["counts"])
    assert counts["stress"] == 1
    assert counts["generated_filler"] == 1
    assert counts["band_mismatch"] >= 1
    assert counts["reviewed_slots"] == 1
    assert counts["paradigm_mismatch"] >= 1
