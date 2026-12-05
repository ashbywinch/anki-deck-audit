"""Authoring contrast sentences — pure templates, dictionary forms, gate."""

from __future__ import annotations

from anki_deck_audit.dictionary import Dictionary
from anki_deck_audit.mining import Candidate, Evidence
from anki_deck_audit.mining_author import (
    author_candidates,
    build_form_sheet,
    generate_pool,
)


def evidence(ru: str, en: str, form: str, candidates: int = 1) -> Evidence:
    return Evidence(
        mining_note_id=1,
        ru=ru,
        en=en,
        form=form,
        candidates=candidates,
        chars=len(ru),
        words=len(ru.split()),
    )


def candidate(
    lemma: str,
    word: str,
    tag: str,
    pos: str,
    meaning: str,
    *,
    classification: str = "GAP",
    note_id: int | None = None,
    best: Evidence | None = None,
    free_slots: int = 4,
) -> Candidate:
    item = best or evidence("Тест.", "Test.", word)
    return Candidate(
        lemma=lemma,
        word=word,
        pos=pos,
        gender=None,
        tag=tag,
        meaning=meaning,
        classification=classification,
        note_ids=(note_id,) if note_id else (),
        interval=10 if note_id else None,
        reps=1 if note_id else 0,
        lapses=0,
        queue=2 if note_id else None,
        related=(),
        evidence=(item,),
        best=item,
        needs_authored_first=False,
        existing_examples=1 if note_id else 0,
        free_slots=free_slots,
        target_note_id=note_id,
    )


def dictionary() -> Dictionary:
    return Dictionary(
        Dictionary.Entries(
            {
                "надеть": Dictionary.Entry(
                    bare="надеть",
                    accented="наде'ть",
                    translations_en="put on",
                    pos="VERB",
                    forms={"past_m": "наде'л", "past_f": "наде'ла", "past_pl": "наде'ли"},
                ),
                "цена": Dictionary.Entry(
                    bare="цена",
                    accented="цена'",
                    translations_en="price",
                    pos="NOUN",
                    gender="femn",
                    forms={"sg_nom": "цена'", "sg_gen": "цены'", "sg_acc": "це'ну"},
                ),
                "важный": Dictionary.Entry(
                    bare="важный",
                    accented="ва'жный",
                    translations_en="important",
                    pos="ADJF",
                    forms={
                        "decl_m_nom": "ва'жный",
                        "decl_f_nom": "ва'жная",
                        "decl_n_nom": "ва'жное",
                        "short_m": "ва'жен",
                        "short_f": "важна'",
                        "short_pl": "важны'",
                    },
                ),
            }
        )
    )


def fields(*examples: str) -> dict[str, str]:
    out = {"Word": "цена́", "Tag": "nf", "Meaning": "price"}
    for index, text in enumerate(examples, start=1):
        names = ("First", "Second", "Third", "Fourth")
        out[f"{names[index - 1]} Exs"] = text
        out[f"{names[index - 1]} Tra"] = "example"
    for index in range(len(examples) + 1, 5):
        names = ("First", "Second", "Third", "Fourth")
        out[f"{names[index - 1]} Exs"] = ""
        out[f"{names[index - 1]} Tra"] = ""
    return out


def test_form_sheet_uses_tag_gender_and_dictionary_forms() -> None:
    noun = build_form_sheet(candidate("цена", "цена́", "nf", "NOUN", "price"), dictionary())
    assert noun.gender == "femn"
    assert noun.branch == "NOUN"
    assert noun.get("nom") == "цена"
    assert noun.get("gen") == "цены"

    verb = build_form_sheet(candidate("надеть", "наде́ть", "v", "INFN", "put on"), dictionary())
    assert verb.branch == "VERB"
    assert verb.get("past_f") == "надела"

    adjective = build_form_sheet(candidate("важный", "ва́жный", "a", "ADJF", "important"), dictionary())
    assert adjective.branch == "ADJF"
    assert adjective.get("adj_f") == "важная"


def test_noun_pool_starts_with_gender_agreement() -> None:
    sheet = build_form_sheet(candidate("цена", "цена́", "nf", "NOUN", "price"), dictionary())
    pool = generate_pool(candidate("цена", "цена́", "nf", "NOUN", "price"), sheet)
    assert pool[0].ru == "Это хорошая цена."
    assert any(item.ru == "У меня нет цены." for item in pool)


def test_author_gap_set_uses_the_mined_sentence_and_three_contrasts() -> None:
    item = candidate(
        "надеть",
        "наде́ть",
        "v",
        "INFN",
        "put on",
        best=evidence("Я надел пальто.", "I put on a coat.", "надел"),
    )
    result = author_candidates([item], dictionary(), {})
    assert result.stats["authored"] == 1
    assert not result.findings
    authored = result.sets[0]
    assert authored.first_ru == "Я надел пальто."
    assert len(authored.sentences) == 3
    assert {sentence.slot for sentence in authored.sentences} == {2, 3, 4}


def test_author_weak_set_fills_only_the_free_slots() -> None:
    item = candidate(
        "цена",
        "цена́",
        "nf",
        "NOUN",
        "price",
        classification="WEAK",
        note_id=1,
        best=evidence("Цены растут.", "Prices are rising.", "цены"),
        free_slots=3,
    )
    result = author_candidates([item], dictionary(), {1: fields("Цена растёт.")})
    assert result.stats["authored"] == 1
    assert result.sets[0].note_id == 1
    assert len(result.sets[0].sentences) == 3


def test_author_skips_a_full_weak_note() -> None:
    item = candidate(
        "цена",
        "цена́",
        "nf",
        "NOUN",
        "price",
        classification="WEAK",
        note_id=1,
        best=evidence("Цены растут.", "Prices are rising.", "цены"),
        free_slots=0,
    )
    result = author_candidates([item], dictionary(), {1: fields("a", "b", "c", "d")})
    assert result.stats["authored"] == 0
    assert result.skipped_full == ("цена",)
