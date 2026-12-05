"""Sentence Mining classification — pure analysis over fake snapshots."""

from __future__ import annotations

from anki_deck_audit.dictionary import Dictionary
from anki_deck_audit.mining import (
    Candidate,
    analyze_mining,
    content_reading,
    headword_index,
    tokenize,
)
from anki_deck_audit.pull import Pull

WORD_DECK = "_Русский Язык::Аудирование (Слова)"
MINING_DECK = "_Русский Язык::Аудирование::1.5 Sentence Mining"


def card(card_id: int, note_id: int, ordinal: int, interval: int) -> Pull.Card:
    return Pull.Card(
        id=card_id,
        note_id=note_id,
        model_name="Russian Vocabulary",
        deck_name=WORD_DECK,
        queue=2,
        card_type=2,
        reps=5,
        lapses=1,
        interval=interval,
        due=0,
        left=0,
        ord=ordinal,
    )


def word_note(note_id: int, word: str, tag: str, meaning: str, *examples: tuple[str, str]) -> Pull.Note:
    fields = {"Word": word, "Tag": tag, "Meaning": meaning}
    for index, (ru, en) in enumerate(examples, start=1):
        names = ("First", "Second", "Third", "Fourth")
        fields[f"{names[index - 1]} Exs"] = ru
        fields[f"{names[index - 1]} Tra"] = en
    return Pull.Note(id=note_id, model_name="Russian Vocabulary", tags=(), fields=fields)


def mining_note(note_id: int, front: str, back: str) -> Pull.Note:
    return Pull.Note(id=note_id, model_name="Basic (and reversed card)", tags=(), fields={"Front": front, "Back": back})


def words_snapshot(notes: list[Pull.Note], intervals: dict[int, int]) -> Pull.DeckSnapshot:
    cards = [card(note_id + 1000, note_id, 0, interval) for note_id, interval in intervals.items()]
    return Pull.DeckSnapshot(deck_name=WORD_DECK, notes=notes, cards=cards)


def mining_snapshot(notes: list[Pull.Note]) -> Pull.DeckSnapshot:
    cards = [card(note_id + 5000, note_id, 0, 100) for note_id in (note.id for note in notes)]
    return Pull.DeckSnapshot(deck_name=MINING_DECK, notes=notes, cards=cards)


def dictionary() -> Dictionary:
    return Dictionary(
        Dictionary.Entries(
            {
                "надеть": Dictionary.Entry(
                    bare="надеть",
                    accented="наде'ть",
                    translations_en="put on",
                    pos="VERB",
                    aspect="perfective",
                    partner="надевать",
                ),
                "показать": Dictionary.Entry(
                    bare="показать",
                    accented="показа'ть",
                    translations_en="show",
                    pos="VERB",
                    aspect="perfective",
                    partner="показывать",
                ),
                "надевать": Dictionary.Entry(
                    bare="надевать",
                    accented="надева'ть",
                    translations_en="put on",
                    pos="VERB",
                    aspect="imperfective",
                    partner="надеть",
                ),
                "показывать": Dictionary.Entry(
                    bare="показывать",
                    accented="пока'зывать",
                    translations_en="show",
                    pos="VERB",
                    aspect="imperfective",
                    partner="показать",
                ),
                "лягушка": Dictionary.Entry(
                    bare="лягушка",
                    accented="лягу'шка",
                    translations_en="frog",
                    pos="NOUN",
                    gender="femn",
                ),
            }
        )
    )


def candidates_by_lemma(candidates: tuple[Candidate, ...]) -> dict[str, Candidate]:
    return {candidate.lemma: candidate for candidate in candidates}


def test_tokenize_repairs_latin_lookalikes_and_stress() -> None:
    assert tokenize("Полотенцe и вода́") == ["Полотенце", "и", "вода"]
    assert content_reading("Полотенцe") is not None


def test_headword_index_pools_examples_and_uses_the_strongest_card() -> None:
    words = words_snapshot(
        [
            word_note(1, "надева́ть", "v", "put on", ("Инна надевает пальто.", "Inna puts on a coat.")),
            word_note(2, "надевать", "v", "put on", ("Он надевает шарф.", "He puts on a scarf.")),
        ],
        {1: 100, 2: 800},
    )
    index = headword_index(words)
    group = index.by_lemma["надевать"]
    assert group.best.interval == 800
    assert group.known
    assert len(group.examples) == 2
    assert {note.note_id for note in group.notes} == {1, 2}


def test_gap_and_weak_and_known_are_classified_by_the_actual_lemma() -> None:
    words = words_snapshot(
        [
            word_note(1, "надева́ть", "v", "put on", ("Инна надевает пальто.", "Inna puts on a coat.")),
            word_note(2, "пока́зывать", "v", "show", ("Я показываю город.", "I show the city.")),
            word_note(3, "вода́", "nf", "water", ("Выпей воды.", "Drink some water.")),
            word_note(4, "пра́вда", "part", "truth", ("Это правда.", "It is true.")),
            word_note(5, "мой", "pron", "my", ("Мой дом.", "My house.")),
            word_note(6, "вы́пить", "v", "drink", ("Выпей воды.", "Drink some water.")),
            word_note(7, "го́род", "nm", "city", ("Это большой город.", "This is a big city.")),
            word_note(8, "пальто́", "nn", "coat", ("Пальто висит здесь.", "The coat hangs here.")),
        ],
        {1: 500, 2: 150, 3: 400, 4: 100, 5: 100, 6: 500, 7: 500, 8: 500},
    )
    mining = mining_snapshot(
        [
            mining_note(101, "Я надел пальто.", "I put on the coat."),
            mining_note(102, "Он показал город.", "He showed the city."),
            mining_note(103, "Это правда.", "It is true."),
            mining_note(104, "Мой дом.", "My house."),
            mining_note(105, "Я выпил воды.", "I drank water."),
        ]
    )
    analysis = analyze_mining(mining, words, dictionary=dictionary())
    found = candidates_by_lemma(analysis.candidates)

    assert set(found) == {"надеть", "показать", "правда", "дом"}
    assert found["надеть"].classification == "GAP"
    assert found["надеть"].word == "наде\u0301ть"
    assert found["надеть"].meaning == "put on"
    assert found["надеть"].related == ("надевать",)
    assert found["показать"].classification == "GAP"
    assert found["правда"].classification == "WEAK"
    assert found["правда"].note_ids == (4,)
    assert found["правда"].word == "пра́вда"
    assert "мой" not in found
    assert analysis.stats["known"] == 3
    assert analysis.stats["weak"] == 1
    assert analysis.stats["gap"] == 3
    assert analysis.stats["candidates"] == 4


def test_two_distinct_related_examples_make_a_word_covered() -> None:
    words = words_snapshot(
        [
            word_note(
                1,
                "пока́зывать",
                "v",
                "show",
                ("Попроси его показать Москву.", "Ask him to show you Moscow."),
                ("Он может показать фото.", "He can show the photo."),
            ),
            word_note(
                2,
                "го́род",
                "nm",
                "city",
                ("Это большой город.", "This is a big city."),
                ("Город стоит на реке.", "The city stands on a river."),
            ),
        ],
        {1: 300, 2: 500},
    )
    mining = mining_snapshot([mining_note(101, "Он показал город.", "He showed the city.")])
    analysis = analyze_mining(mining, words, dictionary=dictionary())
    assert analysis.stats["covered"] == 1
    assert analysis.stats["candidates"] == 0


def test_one_related_example_is_not_coverage() -> None:
    words = words_snapshot(
        [
            word_note(
                1,
                "пока́зывать",
                "v",
                "show",
                ("Попроси его показать Москву.", "Ask him to show you Moscow."),
            ),
            word_note(2, "го́род", "nm", "city", ("Это большой город.", "This is a big city.")),
        ],
        {1: 300, 2: 500},
    )
    mining = mining_snapshot([mining_note(101, "Он показал город.", "He showed the city.")])
    analysis = analyze_mining(mining, words, dictionary=dictionary())
    assert analysis.stats["covered"] == 0
    assert analysis.stats["candidates"] == 1


def test_pronominal_homographs_and_names_are_not_candidates() -> None:
    words = words_snapshot([word_note(1, "вода́", "nf", "water")], {1: 400})
    mining = mining_snapshot(
        [
            mining_note(101, "К тому же он ушёл.", "Besides, he left."),
            mining_note(102, "Волков пришёл.", "Volkov came."),
        ]
    )
    analysis = analyze_mining(mining, words, dictionary=dictionary())
    found = {candidate.lemma for candidate in analysis.candidates}
    assert "том" not in found
    assert "волков" not in found


def test_duplicate_lemmas_get_one_candidate_with_all_evidence() -> None:
    words = words_snapshot(
        [
            word_note(1, "вода́", "nf", "water"),
            word_note(2, "пальто́", "nn", "coat", ("Пальто висит здесь.", "The coat hangs here.")),
            word_note(3, "ша́пка", "nf", "hat", ("Шапка лежит тут.", "The hat lies here.")),
        ],
        {1: 400, 2: 500, 3: 500},
    )
    mining = mining_snapshot(
        [
            mining_note(101, "Я надел пальто.", "I put on the coat."),
            mining_note(102, "Он надел шапку.", "He put on a hat."),
        ]
    )
    analysis = analyze_mining(mining, words, dictionary=dictionary())
    found = candidates_by_lemma(analysis.candidates)
    assert len(found) == 1
    assert len(found["надеть"].evidence) == 2


def test_homograph_notes_do_not_mask_the_real_headword() -> None:
    # мо́жет (adv, 755d) and мочь (v, 163d) share a lemma; the verb is weak.
    # дорого́й (a, 733d) and доро́га (nf, 459d) share short forms; the noun
    # is known.  лу́чше (part, 897d) and хоро́ший (a, 369d) share a lemma; the
    # adjective is known.
    words = words_snapshot(
        [
            word_note(1, "мо́жет", "adv", "maybe", ("Может быть.", "Maybe.")),
            word_note(2, "мочь", "v", "be able", ("Я могу писать.", "I can write.")),
            word_note(3, "дорого́й", "a", "expensive", ("Дорогой дом.", "An expensive house.")),
            word_note(4, "доро́га", "nf", "road", ("Дорога длинная.", "The road is long.")),
            word_note(5, "лу́чше", "part", "better", ("Лучше поздно.", "Better late.")),
            word_note(6, "хоро́ший", "a", "good", ("Хороший дом.", "A good house.")),
        ],
        {1: 755, 2: 163, 3: 733, 4: 459, 5: 897, 6: 369},
    )
    mining = mining_snapshot(
        [
            mining_note(101, "Ты можешь писать.", "You can write."),
            mining_note(102, "Дороги закрыты.", "The roads are closed."),
            mining_note(103, "В хорошем доме.", "In a good house."),
        ]
    )
    analysis = analyze_mining(mining, words, dictionary=dictionary())
    found = candidates_by_lemma(analysis.candidates)
    assert found["мочь"].classification == "WEAK"
    assert found["мочь"].interval == 163
    assert "дорога" not in found
    assert "хороший" not in found


def test_single_word_note_requests_an_authored_first_example() -> None:
    words = words_snapshot([word_note(1, "вода́", "nf", "water")], {1: 400})
    mining = mining_snapshot([mining_note(101, "Лягушка", "Frog")])
    analysis = analyze_mining(mining, words, dictionary=dictionary())
    found = candidates_by_lemma(analysis.candidates)
    assert found["лягушка"].needs_authored_first
    assert found["лягушка"].best.ru == "Лягушка"
