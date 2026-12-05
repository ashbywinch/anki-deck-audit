"""Mining apply model: fields, gate, templates, loader, dry-run."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, override

from conftest import allow_morphology
from pyfakefs.fake_filesystem import FakeFilesystem

from anki_deck_audit.ankiconnect import AnkiConnect
from anki_deck_audit.mining_apply import MiningApply
from anki_deck_audit.mining_author import MiningAuthor
from anki_deck_audit.sentences import Sentences


def gap_set() -> MiningAuthor.MiningSet:
    return MiningAuthor.MiningSet(
        lemma="дать",
        word="дать",
        tag="v",
        meaning="give",
        classification="GAP",
        note_id=None,
        first_ru="Я дала обещание.",
        first_en="I made a commitment.",
        pos="INFN",
        sentences=(
            Sentences.Sentence(slot=2, ru="Вчера он дал это.", en="Yesterday he did it."),
            Sentences.Sentence(slot=3, ru="Вчера она дала это.", en="Yesterday she did it."),
            Sentences.Sentence(slot=4, ru="Вчера они дали это.", en="Yesterday they did it."),
        ),
    )


def test_sentence_normalization_ignores_stress_case_and_punctuation() -> None:
    assert MiningApply.normalize_sentence("Это общеизве́стно.") == "это общеизвестно"
    assert MiningApply.normalize_sentence("Это   общеизвестно!") == "это общеизвестно"


def test_new_note_fields_include_frequency_and_lengths() -> None:
    fields = MiningApply.new_note_fields(gap_set())
    assert fields["Frequency"] == "0"
    assert fields["Word"] == "дать"
    assert fields["First Exs"] == "Я дала обещание."
    assert fields["Length 2"] == str(len("Вчера он дал это."))
    assert fields["Second Exs"] == "Вчера он дал это."


def test_patch_fields_only_touches_the_authored_slots() -> None:
    patch = MiningApply.patch_fields(gap_set())
    assert set(patch) == {
        "Second Exs",
        "Second Tra",
        "Length 2",
        "Third Exs",
        "Third Tra",
        "Length 3",
        "Fourth Exs",
        "Fourth Tra",
        "Length 4",
    }
    assert "First Exs" not in patch


def test_validate_sets_accepts_a_well_formed_gap() -> None:
    assert MiningApply.validate_sets([gap_set()], {}) == []


def test_validate_sets_rejects_an_empty_first_example() -> None:
    bad = MiningAuthor.MiningSet(
        lemma="дать",
        word="дать",
        tag="v",
        meaning="give",
        classification="GAP",
        note_id=None,
        first_ru="",
        first_en="",
        pos="INFN",
        sentences=gap_set().sentences,
    )
    assert MiningApply.validate_sets([bad], {})


def test_trusted_set_skips_the_pymorphy_form_gate() -> None:
    trusted = MiningAuthor.MiningSet(
        lemma="напряг",
        word="напряг",
        tag="nm",
        meaning="tension",
        classification="GAP",
        note_id=None,
        first_ru="В моей жизни и так достаточно напрягов.",
        first_en="I have enough pressure in my life as it is.",
        pos="NOUN",
        trusted=True,
        sentences=(Sentences.Sentence(slot=2, ru="Этот напряг быстро прошёл.", en="That tension passed quickly."),),
    )
    assert MiningApply.validate_sets([trusted], {}) == []


def test_templates_use_top_level_tts_not_conditionals() -> None:
    by_name = {template.name: template for template in MiningApply.MINING_TEMPLATES}
    assert set(by_name) == {
        "Listening",
        "Speaking",
        "Listening2",
        "Speaking2",
        "Listening3",
        "Speaking3",
        "Listening4",
        "Speaking4",
    }
    for template in by_name.values():
        assert "{{tts ru_RU:" in template.front + template.back
        assert "{{#" not in template.front + template.back


def test_load_mining_sets_reads_lists_and_skips_summary(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    allow_morphology(fs)
    payload = gap_set().to_payload()
    (tmp_path / "a.json").write_text(json.dumps([payload]), encoding="utf-8")
    (tmp_path / "b.json").write_text(json.dumps(payload), encoding="utf-8")
    (tmp_path / "summary.json").write_text(json.dumps({"stats": {}}), encoding="utf-8")
    sets = MiningApply.load_mining_sets(tmp_path)
    assert len(sets) == 2
    assert sets[0].lemma == "дать"


class _FakeTransport(AnkiConnect.Transport):
    def __init__(self, owner: Any) -> None:
        super().__init__("http://fake.invalid")
        self.owner = owner

    @override
    def send(self, request: AnkiConnect.Request) -> Any:
        return self.owner.handle(request["action"], **request["params"])


class DryRunClient(AnkiConnect):
    def __init__(self) -> None:
        super().__init__("http://fake.invalid")
        self.transport = _FakeTransport(self)
        self.calls: list[str] = []

    def handle(self, action: str, **params: Any) -> Any:
        self.calls.append(action)
        if action == "findNotes":
            return []
        if action == "notesInfo":
            return []
        if action == "findCards":
            return []
        if action == "cardsInfo":
            return []
        if action == "modelTemplates":
            return {"Speak Word": {"Front": "", "Back": "<span>{{Audio}}</span>"}}
        if action == "deckNames":
            return []
        raise AssertionError(f"unexpected action {action}")

    @override
    def invoke(self, action: str, **params: Any) -> Any:
        return self.handle(action, **params)


def test_dry_run_writes_nothing(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    allow_morphology(fs)
    client = DryRunClient()
    report = MiningApply.apply_mining_sets(
        client,
        [gap_set()],
        MiningApply.MiningApplyOptions(
            dry_run=True,
            backup_dir=tmp_path / "backups",
            manifest_path=tmp_path / "manifest.json",
        ),
    )
    assert report.created == 1
    assert report.cards_suspended == 2
    assert "addNotes" not in client.calls
    assert "updateNoteFields" not in client.calls
    assert not (tmp_path / "manifest.json").exists()

    @override
    def invoke(self, action: str, **params: Any) -> Any:
        return self.handle(action, **params)


class SuspendClient(AnkiConnect):
    def __init__(self) -> None:
        super().__init__("http://fake.invalid")
        self.transport = _FakeTransport(self)
        self.calls: list[str] = []
        self.suspended: set[int] = set()

    def handle(self, action: str, **params: Any) -> Any:
        self.calls.append(action)
        if action == "findCards":
            return [10]
        if action == "cardsInfo":
            return [
                {
                    "cardId": 10,
                    "note": 1,
                    "modelName": "Russian Vocabulary",
                    "deckName": "_Русский Язык::Аудирование (Слова)",
                    "queue": 2,
                    "type": 2,
                    "reps": 5,
                    "lapses": 1,
                    "interval": 40,
                    "due": 0,
                    "left": 0,
                    "ord": 0,
                }
            ]
        if action == "areSuspended":
            return [card in self.suspended for card in params["cards"]]
        if action == "suspend":
            self.suspended.update(params["cards"])
            return True
        if action == "exportPackage":
            return True
        raise AssertionError(f"unexpected action {action}")


def test_suspend_amended_words_is_targeted_and_backed_up(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    allow_morphology(fs)
    manifest = tmp_path / "mining.json"
    manifest.write_text(json.dumps({"updated": [{"note_id": 1, "lemma": "мочь"}]}), encoding="utf-8")
    client = SuspendClient()
    report = MiningApply.suspend_amended_words(
        client,
        manifest,
        MiningApply.AmendOptions(
            dry_run=False,
            backup_dir=tmp_path / "backups",
            out_manifest=tmp_path / "suspensions.json",
        ),
    )
    assert report["suspended"] == 1
    assert client.suspended == {10}
    assert "exportPackage" in client.calls
    assert (tmp_path / "suspensions.json").exists()
