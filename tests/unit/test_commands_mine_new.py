"""mine-new filters the whole-deck analysis to the cut-off notes."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from conftest import allow_morphology
from pyfakefs.fake_filesystem import FakeFilesystem

from anki_deck_audit.commands import mine_new as mine_new_module
from anki_deck_audit.commands.mine_new import MineNewDeps, MineNewRequest
from anki_deck_audit.mining import Candidate, Evidence


class Note:
    def __init__(self, note_id: int) -> None:
        self.id = note_id


class Deck:
    def __init__(self, notes: list[Note]) -> None:
        self.notes = notes


def test_mine_new_keeps_gap_candidates_evidenced_by_new_notes(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    allow_morphology(fs)
    evidence = Evidence(
        mining_note_id=10,
        ru="Куст растёт.",
        en="The bush grows.",
        form="куст",
        candidates=1,
        chars=12,
        words=2,
    )
    candidate = Candidate(
        lemma="куст",
        word="куст",
        pos="NOUN",
        gender="masc",
        tag="nm",
        meaning="bush",
        classification="GAP",
        note_ids=(),
        interval=None,
        reps=0,
        lapses=0,
        queue=None,
        related=(),
        evidence=(evidence,),
        best=evidence,
        needs_authored_first=False,
    )

    out = tmp_path / "mining-new.json"
    assert (
        mine_new_module.mine_new(
            object(),
            MineNewRequest(since="1970-01-01", out=out, dictionary_dir=tmp_path),
            MineNewDeps(
                pull=lambda client, deck: Deck([Note(10)]),
                analyze=lambda *args, **kwargs: SimpleNamespace(candidates=[candidate]),
                load=lambda path: {},
                dictionary_factory=lambda data: data,
            ),
        )
        == 0
    )
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert [item["lemma"] for item in payload["candidates"]] == ["куст"]
