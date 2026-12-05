"""Offline dictionary: stress conversion, lookups, and tags."""

from __future__ import annotations

from pathlib import Path

from conftest import allow_morphology
from pyfakefs.fake_filesystem import FakeFilesystem

from anki_deck_audit.dictionary import (
    Dictionary,
    load_dictionary,
    normalize,
    stress_marks,
    strip_marks,
)


def write_table(path: Path, header: str, rows: list[str]) -> None:
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")


def test_stress_marks_convert_apostrophes_to_anki_acute() -> None:
    assert stress_marks("челове'к") == "челове\u0301к"
    assert strip_marks("челове\u0301к") == "человек"
    assert normalize("Челове'к") == "человек"


def test_load_dictionary_reads_stress_meaning_partner_and_forms(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    allow_morphology(fs)
    write_table(
        tmp_path / "verbs.csv",
        "bare,accented,translations_en,translations_de,aspect,partner,past_m,past_f,presfut_sg1",
        [
            "надеть,наде'ть,put on,anziehen,perfective,надевать,наде'л,наде'ла,наде'ну",
            "надевать,надева'ть,put on,anziehen,imperfective,надеть,надева'л,надева'ла,надева'ю",
        ],
    )
    write_table(
        tmp_path / "nouns.csv",
        "bare,accented,translations_en,translations_de,gender,partner,sg_nom,sg_gen",
        ["вода,вода',water,Wasser,femn,,вода',воды'"],
    )
    dictionary = Dictionary(load_dictionary(tmp_path))

    verb = dictionary.lookup("надеть")
    assert verb is not None
    assert verb.word == "наде\u0301ть"
    assert verb.meaning == "put on"
    assert verb.partner == "надевать"
    assert verb.form("past_f") == "наде\u0301ла"

    assert dictionary.meaning("вода") == "water"
    assert dictionary.tag("вода", "NOUN", "femn") == "nf"
    assert dictionary.tag("надеть", "INFN", None) == "v"
    assert dictionary.partner("надевать") == "надеть"


def test_missing_dictionary_is_empty_not_an_error(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    allow_morphology(fs)
    dictionary = Dictionary(load_dictionary(tmp_path))
    assert dictionary.lookup("надеть") is None
    assert dictionary.word("наде'ть") == "надеть"
    assert dictionary.meaning("надеть") == ""
