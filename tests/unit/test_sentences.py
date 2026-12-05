"""Sentence-set model and quality gate — pure, no Anki."""

from __future__ import annotations

import json
from pathlib import Path

from conftest import allow_morphology
from pyfakefs.fake_filesystem import FakeFilesystem

from anki_deck_audit.sentences import (
    Sentence,
    SentenceSet,
    field_updates,
    free_slots,
    load_sentence_sets,
    validate,
)


def fields(word: str, tag: str, *, first: str = "", **overrides: str) -> dict[str, str]:
    out = {
        "Word": word,
        "Tag": tag,
        "Meaning": "meaning",
        "First Exs": first,
        "First Tra": "first",
        "Second Exs": "",
        "Second Tra": "",
        "Third Exs": "",
        "Third Tra": "",
        "Fourth Exs": "",
        "Fourth Tra": "",
    }
    out.update(overrides)
    return out


def sentence_set(*sentences: tuple[int, str, str]) -> SentenceSet:
    return SentenceSet(
        note_id=1,
        word="вода́",
        sentences=tuple(Sentence(slot=slot, ru=ru, en=en) for slot, ru, en in sentences),
    )


WATER = fields("вода́", "nf", first="Выпей воды.")
WATER_SET = sentence_set(
    (2, "Холодная вода стоит в кувшине.", "Cold water stands in the jug."),
    (3, "Я выпил стакан воды.", "I drank a glass of water."),
    (4, "В воде плавают рыбы.", "Fish swim in the water."),
)


def test_valid_set_passes() -> None:
    assert validate(WATER_SET, WATER) == []


def test_missing_target_form_is_a_finding() -> None:
    bad = sentence_set(
        (2, "Холодная жидкость стоит в кувшине.", "Cold liquid stands in the jug."),
        (3, "Я выпил стакан воды.", "I drank a glass of water."),
        (4, "В воде плавают рыбы.", "Fish swim in the water."),
    )
    messages = [finding.message for finding in validate(bad, WATER)]
    assert any("no form of" in message for message in messages)


def test_duplicate_sentence_is_a_finding() -> None:
    bad = sentence_set(
        (2, "В воде плавают рыбы.", "Fish swim in the water."),
        (3, "В воде плавают рыбы.", "Fish swim in the water."),
        (4, "Я выпил стакан воды.", "I drank a glass of water."),
    )
    messages = [finding.message for finding in validate(bad, WATER)]
    assert any("duplicate Russian" in message for message in messages)


def test_overlong_sentence_is_a_finding() -> None:
    bad = sentence_set(
        (2, "Очень холодная вода стоит в большом кувшине на столе.", "Cold water stands in the jug."),
        (3, "Я выпил стакан воды.", "I drank a glass of water."),
        (4, "В воде плавают рыбы.", "Fish swim in the water."),
    )
    messages = [finding.message for finding in validate(bad, WATER)]
    assert any("chars" in message for message in messages)


def test_filled_slot_is_only_acceptable_when_identical() -> None:
    same = sentence_set((2, "Холодная вода стоит в кувшине.", "Cold water stands in the jug."))
    already = fields(
        "вода́", "nf", **{"Second Exs": "Холодная вода стоит в кувшине.", "Second Tra": "Cold water stands in the jug."}
    )
    assert validate(same, already) == []

    different = fields("вода́", "nf", **{"Second Exs": "Другое предложение.", "Second Tra": "Other."})
    messages = [finding.message for finding in validate(same, different)]
    assert any("already filled" in message for message in messages)


def test_common_gender_needs_both_agreements() -> None:
    nf = fields("судья́", "nc")
    both = SentenceSet(
        note_id=1,
        word="судья́",
        sentences=(
            Sentence(slot=2, ru="Судья объявил приговор.", en="The judge announced the verdict."),
            Sentence(slot=3, ru="Судья объявила решение.", en="The judge announced the decision."),
            Sentence(slot=4, ru="Мы ждали судью два часа.", en="We waited for the judge for two hours."),
        ),
    )
    assert validate(both, nf) == []

    one = SentenceSet(
        note_id=1,
        word="судья́",
        sentences=(
            Sentence(slot=2, ru="Судья объявил приговор.", en="The judge announced the verdict."),
            Sentence(slot=3, ru="Судья вошёл в зал.", en="The judge entered the hall."),
            Sentence(slot=4, ru="Мы ждали судью два часа.", en="We waited for the judge for two hours."),
        ),
    )
    messages = [finding.message for finding in validate(one, nf)]
    assert any("common-gender" in message for message in messages)


def test_adjective_forms_must_contrast_gender() -> None:
    adjective = fields("ве́чный", "a")
    good = SentenceSet(
        note_id=1,
        word="ве́чный",
        sentences=(
            Sentence(slot=2, ru="Это вечный вопрос.", en="This is an eternal question."),
            Sentence(slot=3, ru="Вечная мерзлота покрывает север.", en="Permafrost covers the north."),
            Sentence(slot=4, ru="Они верят в вечную любовь.", en="They believe in eternal love."),
        ),
    )
    assert validate(good, adjective) == []

    flat = SentenceSet(
        note_id=1,
        word="ве́чный",
        sentences=(
            Sentence(slot=2, ru="Это вечный вопрос.", en="This is an eternal question."),
            Sentence(slot=3, ru="Вечный холод царит здесь.", en="Eternal cold reigns here."),
            Sentence(slot=4, ru="Он ищет вечный ответ.", en="He seeks an eternal answer."),
        ),
    )
    messages = [finding.message for finding in validate(flat, adjective)]
    assert any("contrast gender" in message for message in messages)


def test_noun_tagged_adjective_is_validated_as_a_noun() -> None:
    noun = fields("сбо́рная", "nf")
    sentence = SentenceSet(
        note_id=1,
        word="сбо́рная",
        sentences=(
            Sentence(slot=2, ru="Новая сборная выиграла матч.", en="The new team won the match."),
            Sentence(slot=3, ru="Без сборной турнир не начнут.", en="The tournament will not start without the team."),
            Sentence(slot=4, ru="Он увидел сборную на поле.", en="He saw the team on the field."),
        ),
    )
    assert validate(sentence, noun) == []


def test_lemma_override_resolves_a_homograph() -> None:
    noun = fields("душ", "nm")
    sentence = SentenceSet(
        note_id=1,
        word="душ",
        lemma="душ",
        sentences=(
            Sentence(slot=2, ru="Горячий душ согрел меня.", en="The hot shower warmed me."),
            Sentence(slot=3, ru="Без душа утром тяжело.", en="It is hard in the morning without a shower."),
            Sentence(slot=4, ru="Он стоял под душем.", en="He stood under the shower."),
        ),
    )
    assert validate(sentence, noun) == []


def test_verb_tag_picks_the_verb_lexeme_of_a_homograph() -> None:
    # «мочь» is also a noun, so the bare lemma's paradigm used to be the
    # noun (мочами, мочи…).  The deck tag must pick the verb lexeme.
    note = fields(
        "мочь",
        "v",
        first="Я могу писать.",
        **{
            "Second Exs": "Я могу прийти завтра.",
            "Second Tra": "I can come tomorrow.",
            "Third Exs": "Он может помочь.",
            "Third Tra": "He can help.",
            "Fourth Exs": "Они могут петь.",
            "Fourth Tra": "They can sing.",
        },
    )
    sentence = SentenceSet(
        note_id=1,
        word="мочь",
        sentences=(
            Sentence(slot=2, ru="Я могу прийти завтра.", en="I can come tomorrow."),
            Sentence(slot=3, ru="Он может помочь.", en="He can help."),
            Sentence(slot=4, ru="Они могут петь.", en="They can sing."),
        ),
    )
    assert validate(sentence, note) == []


def test_pos_override_treats_a_particle_as_invariant() -> None:
    particle = fields("всего́", "part")
    sentence = SentenceSet(
        note_id=1,
        word="всего́",
        lemma="всего",
        pos="ADVB",
        sentences=(
            Sentence(slot=2, ru="У нас всего три дня.", en="We have only three days."),
            Sentence(slot=3, ru="Он всего лишь ребёнок.", en="He is only a child."),
            Sentence(slot=4, ru="Это всего минута.", en="It is only a minute."),
        ),
    )
    assert validate(sentence, particle) == []


def test_invariant_override_allows_an_indeclinable_noun() -> None:
    noun = fields("жалюзи́", "nn")
    sentence = SentenceSet(
        note_id=1,
        word="жалюзи́",
        lemma="жалюзи",
        invariant=True,
        sentences=(
            Sentence(slot=2, ru="Новые жалюзи висели на окне.", en="New blinds hung on the window."),
            Sentence(slot=3, ru="Без жалюзи окно светлее.", en="The window is brighter without blinds."),
            Sentence(slot=4, ru="Он открыл жалюзи.", en="He opened the blinds."),
        ),
    )
    assert validate(sentence, noun) == []


def test_plural_only_noun_skips_gender_agreement() -> None:
    noun = fields("отхо́ды", "n-")
    sentence = SentenceSet(
        note_id=1,
        word="отхо́ды",
        sentences=(
            Sentence(slot=2, ru="Отходы вывезли утром.", en="The waste was taken away in the morning."),
            Sentence(slot=3, ru="Без отходов производство чище.", en="Production is cleaner without waste."),
            Sentence(slot=4, ru="Об отходах писали.", en="They wrote about the waste."),
        ),
    )
    assert validate(sentence, noun) == []


def test_free_slots_lists_only_empty_examples() -> None:
    assert free_slots(WATER) == [2, 3, 4]
    assert free_slots({**WATER, "Second Exs": "занято"}) == [3, 4]


def test_field_updates_skip_identical_slots() -> None:
    updates = field_updates(WATER_SET, WATER)
    assert updates["Second Exs"] == "Холодная вода стоит в кувшине."
    assert updates["Second Tra"] == "Cold water stands in the jug."
    assert updates["Length 2"] == str(len("Холодная вода стоит в кувшине."))

    identical = field_updates(WATER_SET, {**WATER, "Second Exs": "Холодная вода стоит в кувшине."})
    assert "Second Exs" not in identical
    assert "Third Exs" in identical


def test_load_sentence_sets_accepts_lists_and_single_objects(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    allow_morphology(fs)
    payload = {
        "note_id": 7,
        "word": "вода́",
        "sentences": [{"slot": 2, "ru": "Вода холодная.", "en": "The water is cold."}],
    }
    (tmp_path / "a.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "b.json").write_text(json.dumps([payload, payload], ensure_ascii=False), encoding="utf-8")
    sets = load_sentence_sets(tmp_path)
    assert [item.note_id for item in sets] == [7, 7, 7]
