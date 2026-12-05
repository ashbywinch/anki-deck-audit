"""Coverage extraction tests — fixture notes, no Anki connection."""

from __future__ import annotations

from anki_deck_audit.coverage import Coverage
from anki_deck_audit.pull import Pull

GENDER_DECK = "_Русский Язык::Говорение::Род"
DATIVE_DECK = "_Русский Язык::Говорение::1.7 ChatGPT Grammar"
CONDITIONAL_DECK = "_Русский Язык::Грамматика::Условное и сослагательное наклонение"
MOTION_DECK = "_Русский Язык::Грамматика::1. Глаголы движения"


def note(note_id: int, front: str, back: str, model: str = "Basic", tags: tuple[str, ...] = ()) -> Pull.Note:
    return Pull.Note(id=note_id, model_name=model, tags=tags, fields={"Front": front, "Back": back})


def test_gender_profile_counts_all_combinations() -> None:
    notes = [
        note(1, "The tall man spoke.", "Высокий мужчина говорил."),
        note(2, "The tall man spoke.", "Высокий мужчина говорил."),
        note(3, "The beautiful girl sang.", "Красивая девушка пела."),
        note(4, "The beautiful girl sang.", "Красивая девушка пела."),
        note(5, "The big window opened.", "Большое окно открылось."),
        note(6, "The big window opened.", "Большое окно открылось."),
        note(7, "The thick jungles were green.", "Густые джунгли были зелёными."),
        note(8, "The thick jungles were green.", "Густые джунгли были зелёными."),
    ]
    coverage = Coverage.analyze_deck(GENDER_DECK, notes)
    assert coverage.profile == "gender"
    assert coverage.axes["adj"] == {"masc/sing": 2, "femn/sing": 2, "neut/sing": 2, "plur": 2}
    assert coverage.axes["past"] == {"masc/sing": 2, "femn/sing": 2, "neut/sing": 2, "plur": 2}
    assert coverage.missing == {}


def test_gender_profile_reports_absent_combinations() -> None:
    notes = [
        note(1, "The tall man spoke.", "Высокий мужчина говорил."),
        note(2, "The big window opened.", "Большое окно открылось."),
    ]
    coverage = Coverage.analyze_deck(GENDER_DECK, notes)
    assert coverage.missing["adj"] == ["femn/sing", "plur"]
    assert coverage.missing["noun"] == ["femn/sing", "plur"]
    assert coverage.missing["past"] == ["femn/sing", "plur"]


def test_dative_adjectives_use_head_noun_case() -> None:
    notes = [
        note(1, "Я дал книгу новой подруге.", "I gave the book to my new friend."),
        note(2, "Он подошёл к старому учителю.", "He approached the old teacher."),
    ]
    coverage = Coverage.analyze_deck(DATIVE_DECK, notes)
    # новой is homographic with genitive — the datv head noun must disambiguate
    assert coverage.axes["adj_datv"] == {"femn/sing": 1, "masc/sing": 1}
    assert "femn/sing" not in coverage.missing.get("adj_datv", [])


def test_conditional_profile_tracks_past_gender() -> None:
    notes = [
        note(1, "If I had time, I would write a book.", "Я бы написал книгу."),
        note(2, "She would have written.", "Она бы написала."),
    ]
    coverage = Coverage.analyze_deck(CONDITIONAL_DECK, notes)
    assert coverage.axes["gender"] == {"masc/sing": 1, "femn/sing": 1}
    assert coverage.missing["gender"] == ["neut/sing", "plur"]


def test_motion_profile_uses_russian_side_whatever_the_direction() -> None:
    notes = [
        note(1, "Я иду в магазин сейчас.", "I am walking to the store now."),
        note(2, "I will bring the book tomorrow.", "Я принесу книгу завтра."),
    ]
    coverage = Coverage.analyze_deck(MOTION_DECK, notes)
    assert coverage.axes["person"]["1per/sing"] == 2
    assert coverage.axes["verb"]["идти"] == 1
    assert coverage.axes["verb"]["принести"] == 1


def test_duplicate_back_texts_are_flagged() -> None:
    notes = [
        note(1, "The tall man spoke.", "Высокий мужчина говорил."),
        note(2, "The tall man talked.", "Высокий мужчина говорил."),
    ]
    coverage = Coverage.analyze_deck(GENDER_DECK, notes)
    assert coverage.duplicates == {"Высокий мужчина говорил.": [1, 2]}


def test_no_profile_reports_none() -> None:
    notes = [note(1, "Anything.", "Что угодно.")]
    coverage = Coverage.analyze_deck("Default", notes)
    assert coverage.profile is None
    assert coverage.axes == {}
