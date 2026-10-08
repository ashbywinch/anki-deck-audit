"""Morphological extraction tests (pymorphy3, deterministic)."""

from __future__ import annotations

from anki_deck_audit.morph import Word, analyze, clean_text


def test_clean_text_strips_tags_and_entities() -> None:
    assert clean_text("<b>&#x27;hi&#x27;</b>") == "'hi'"


def test_analyze_extracts_agreement_features() -> None:
    words = analyze("Высокий мужчина говорил.")
    by_norm = {word.normalized: word for word in words}
    adjective = by_norm["высокий"]
    assert adjective.pos == "ADJF"
    assert (adjective.gender, adjective.number) == ("masc", "sing")
    noun = by_norm["мужчина"]
    assert noun.pos == "NOUN"
    assert (noun.gender, noun.number) == ("masc", "sing")
    verb = by_norm["говорить"]
    assert verb.pos == "VERB"
    assert verb.tense == "past"
    assert verb.gender == "masc"


def test_analyze_marks_unknown_tokens() -> None:
    words = analyze("ъъъ ой")
    unknown = [word for word in words if word.pos == "UNKN"]
    assert any(word.text == "ъъъ" for word in unknown)

def test_gender_number_property_plural() -> None:
    plur = Word(
        text="джунгли", normalized="джунгли", pos="NOUN", gender=None, number="plur",
        case="nomn", tense=None, aspect=None, person=None,
    )
    assert plur.gender_number == "plur"
    masc = Word(
        text="дом", normalized="дом", pos="NOUN", gender="masc", number="sing",
        case="nomn", tense=None, aspect=None, person=None,
    )
    assert masc.gender_number == "masc/sing"