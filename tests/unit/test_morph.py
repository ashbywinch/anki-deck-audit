"""Morphological extraction tests (pymorphy3, deterministic)."""

from __future__ import annotations

from anki_deck_audit.morphology import Morphology


def test_clean_text_strips_tags_and_entities() -> None:
    assert Morphology.clean_text("<b>&#x27;hi&#x27;</b>") == "'hi'"


def test_analyze_extracts_agreement_features() -> None:
    words = Morphology.analyze("Высокий мужчина говорил.")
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
    words = Morphology.analyze("ъъъ ой")
    unknown = [word for word in words if word.pos == "UNKN"]
    assert any(word.text == "ъъъ" for word in unknown)


def test_stress_marks_are_stripped_before_parsing() -> None:
    # pymorphy3 cannot parse the combining acute accent Anki stores.
    assert Morphology.strip_stress("вода́") == "вода"
    assert Morphology.lemma("вода́") == "вода"
    assert Morphology.lemma("судья́") == "судья"
    assert Morphology.lemma("светло́") == "светло"


def test_lemma_ignores_surrounding_whitespace() -> None:
    assert Morphology.lemma("  прибыва́ть  ") == "прибывать"
    assert Morphology.paradigm("  прибыва́ть  ")


def test_paradigm_keeps_finite_forms_and_distinct_signatures() -> None:
    forms = Morphology.paradigm("устава́ть")
    texts = {form.text for form in forms}
    assert {"устаю", "уставала", "устают"} <= texts
    assert not any(form.pos in {"PRTF", "PRTS", "GRND"} for form in forms)
    assert len({form.signature for form in forms}) == len(forms)


def test_paradigm_pos_picks_the_tag_lexeme_not_the_homograph() -> None:
    # «мочь» is a verb and a noun; «том» a volume and a form of «тот».
    verb = {form.text for form in Morphology.paradigm("мочь", frozenset({"INFN", "VERB"}))}
    assert {"могу", "может", "могут"} <= verb
    assert "мочами" not in verb
    noun = {form.text for form in Morphology.paradigm("том", frozenset({"NOUN"}))}
    assert {"том", "тома", "томом", "томе"} <= noun
    assert "те" not in noun


def test_read_tokens_includes_adverbs_and_hyphenated_words() -> None:
    words = Morphology.read_tokens("Когда-то здесь было светло.")
    by_text = {word.text: word for word in words}
    assert by_text["когда-то"].pos == "ADVB"
    assert by_text["светло"].pos in {"ADVB", "PRED"}


def test_gender_number_property_plural() -> None:
    plur = Morphology.Word(
        text="джунгли",
        normalized="джунгли",
        pos="NOUN",
        gender=None,
        number="plur",
        case="nomn",
        tense=None,
        aspect=None,
        person=None,
    )
    assert plur.gender_number == "plur"
    masc = Morphology.Word(
        text="дом",
        normalized="дом",
        pos="NOUN",
        gender="masc",
        number="sing",
        case="nomn",
        tense=None,
        aspect=None,
        person=None,
    )
    assert masc.gender_number == "masc/sing"
