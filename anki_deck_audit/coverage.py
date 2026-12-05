"""Coverage analysis: which grammar combinations each deck tests.

Profiles are keyed by substrings of deck names. Each profile extracts
``(axis, combination, lemma)`` triples from the Russian side of each note.
Combinations absent from a profile's expected set, combinations with a
single source note, and lemmas that appear in exactly one combination are
reported as gaps and thin spots. Duplicate Russian sentences are flagged.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from anki_deck_audit.morphology import Morphology
from anki_deck_audit.pull import Pull


@dataclass(frozen=True)
class Coverage:
    """The grammar-coverage profiles and their analysis."""

    lang: str = "ru"

    EXPECTED_GENDER_COMBOS = ["masc/sing", "femn/sing", "neut/sing", "plur"]
    EXPECTED_PERSON_COMBOS = [
        "1per/sing",
        "2per/sing",
        "3per/sing",
        "1per/plur",
        "2per/plur",
        "3per/plur",
    ]

    LAZY_CASE_FROM_NOTE = re.compile(r"\(\s*([^)]*[Cc]ase[^)]*)\)")
    STEM_ANNOTATION = re.compile(r"Stem:\s*([^()]*?)\s*\(([^)]*)\)")
    PAIR_ANNOTATION = re.compile(r"Pair:\s*([^)]+)")
    _CASE_NAME_TO_CODE = {
        "nominative": "nomn",
        "genitive": "gent",
        "dative": "datv",
        "accusative": "accs",
        "instrumental": "ablt",
        "prepositional": "loct",
    }
    _IMPERSONAL_EXPERIENCER = {
        "нужно",
        "нельзя",
        "надо",
        "хочется",
        "нравится",
        "кажется",
        "страшно",
        "скучно",
        "жаль",
        "ясно",
        "весело",
        "одиноко",
        "плохо",
    }

    Feature = tuple[str, str, str]  # (axis, combo, lemma)

    class Expected(dict[str, list[str]]):
        """Axis -> expected combination list."""

    class AxisCombos(dict[str, list[str]]):
        """Axis -> combination list."""

    class AxisLemmas(dict[str, list[str]]):
        """Axis -> lemma list."""

    @dataclass(frozen=True)
    class FeatureInput:
        """The text and parsed words one profile's extractor reads."""

        front: str
        back: str
        words: list[Morphology.Word]

    AxisFunction = Callable[[FeatureInput], Iterable[Feature]]

    @dataclass(frozen=True)
    class Profile:
        name: str
        matchers: tuple[str, ...]
        field: str  # "front" or "back" — which Anki field holds the Russian
        expected: Any
        extractor: Coverage.AxisFunction

    @staticmethod
    def _case_from_annotation(text: str) -> str | None:
        match = Coverage.LAZY_CASE_FROM_NOTE.search(text)
        if not match:
            return None
        lowered = match.group(1).lower()
        for name, code in Coverage._CASE_NAME_TO_CODE.items():
            if name in lowered:
                return code
        return None

    @staticmethod
    def _first_finite_verb(words: Sequence[Morphology.Word]) -> Morphology.Word | None:
        return next((w for w in words if w.pos == "VERB"), None)

    @staticmethod
    def _gender_word(word: Morphology.Word) -> Iterable[Feature]:
        if word.pos == "UNKN":
            yield ("unparsed", word.text, word.text)
        elif word.is_adjective:
            yield ("adj", word.gender_number, word.normalized)
        elif word.pos == "NOUN" and (word.gender is not None or word.number == "plur"):
            yield ("noun", word.gender_number, word.normalized)
        elif word.is_past and word.is_verb:
            yield ("past", word.gender_number, word.normalized)

    @staticmethod
    def _gender_features(source: FeatureInput) -> Iterable[Feature]:
        front, back, words = source.front, source.back, source.words
        del front, back
        for word in words:
            yield from Coverage._gender_word(word)
        noun_gender = next((w.gender for w in words if w.pos == "NOUN" and w.case == "nomn" and w.gender), None)
        verb_gender = next((w.gender for w in words if w.is_past and w.is_verb and w.gender), None)
        if Coverage._gender_mismatch(noun_gender, verb_gender):
            yield ("mismatch", f"{noun_gender}->{verb_gender}", "agreement")

    @staticmethod
    def _dative_word(word: Morphology.Word, index: int, words: list[Morphology.Word]) -> Iterable[Feature]:
        if word.pos == "UNKN":
            yield ("unparsed", word.text, word.text)
        elif word.is_adjective:
            # Feminine dative adjectives are homographs of the genitive
            # (новой, молодой) — trust the dative head noun that follows.
            head = words[index + 1] if index + 1 < len(words) else None
            is_dative = word.case == "datv" or (
                word.case == "gent" and head is not None and head.pos == "NOUN" and head.case == "datv"
            )
            if is_dative:
                yield ("adj_datv", word.gender_number, word.normalized)
        elif word.pos == "NOUN" and word.case == "datv" and word.gender:
            yield ("noun_datv", word.gender_number, word.normalized)

    @staticmethod
    def _dative_construction(words: list[Morphology.Word], dative_nouns: list[Morphology.Word]) -> Iterable[Feature]:
        if not dative_nouns:
            return
        preps = {w.normalized for w in words if w.pos == "PREP"}
        for preposition in ("к", "по"):
            if preposition in preps:
                yield ("construction", f"{preposition}+dat", preposition)
                return
        normals = {w.normalized for w in words}
        if "лет" in normals:
            yield ("construction", "dat+age", "лет")
        elif normals & Coverage._IMPERSONAL_EXPERIENCER:
            yield ("construction", "dat+impersonal", "predicate")
        else:
            yield ("construction", "dat+recipient", "verb")

    @staticmethod
    def _dative_features(source: FeatureInput) -> Iterable[Feature]:
        front, back, words = source.front, source.back, source.words
        del back
        dative_nouns = [w for w in words if w.pos == "NOUN" and w.case == "datv" and w.gender]
        for index, word in enumerate(words):
            yield from Coverage._dative_word(word, index, words)
        yield from Coverage._dative_construction(words, dative_nouns)
        del front

    @staticmethod
    def _person_combo(word: Morphology.Word) -> str:
        if word.person:
            return word.person_number
        if word.is_past:
            return f"past:{word.gender_number}"
        return f"{word.tense or '?'}/?"

    @staticmethod
    def _motion_features(source: FeatureInput) -> Iterable[Feature]:
        front, back, words = source.front, source.back, source.words
        for word in words:
            if word.pos == "UNKN":
                yield ("unparsed", word.text, word.text)
            elif word.pos == "VERB":
                yield ("person", Coverage._person_combo(word), word.normalized)
                yield ("verb", word.normalized, word.normalized)
        match = Coverage.STEM_ANNOTATION.search(back)
        if match:
            annotation = match.group(2).lower()
            if "multi" in annotation:
                yield ("stem", "multi", match.group(1).strip())
            elif "uni" in annotation:
                yield ("stem", "uni", match.group(1).strip())
            else:
                yield ("stem", "other", match.group(1).strip())
        else:
            yield ("stem", "none", "")
        del front

    @staticmethod
    def _future_features(source: FeatureInput) -> Iterable[Feature]:
        front, back, words = source.front, source.back, source.words
        del front, back
        for index, word in enumerate(words):
            if word.pos == "UNKN":
                yield ("unparsed", word.text, word.text)
            elif word.pos == "VERB" and word.tense == "futr":
                yield ("person", Coverage._person_combo(word), word.normalized)
                next_word = words[index + 1] if index + 1 < len(words) else None
                strategy = (
                    "analytic" if word.normalized == "быть" and next_word and next_word.pos == "INFN" else "synthetic"
                )
                yield ("strategy", strategy, word.normalized)
                yield ("verb", word.normalized, word.normalized)

    @staticmethod
    def _reflexive_features(source: FeatureInput) -> Iterable[Feature]:
        front, back, words = source.front, source.back, source.words
        del front, back
        for word in words:
            if word.pos == "UNKN":
                yield ("unparsed", word.text, word.text)
            elif word.is_verb and word.text.endswith(("ся", "сь")):
                yield ("person", Coverage._person_combo(word), word.normalized)
                yield ("ending", word.text[-2:], word.normalized)
                yield ("verb", word.normalized, word.normalized)
            elif word.is_verb:
                yield ("nonreflexive", word.normalized, word.normalized)

    @staticmethod
    def _case_features(source: FeatureInput) -> Iterable[Feature]:
        front, back, words = source.front, source.back, source.words
        del front
        for word in words:
            if word.pos == "UNKN":
                yield ("unparsed", word.text, word.text)
            elif word.pos == "VERB":
                yield ("person", Coverage._person_combo(word), word.normalized)
                yield ("verb", word.normalized, word.normalized)
        verb = Coverage._first_finite_verb(words)
        case = Coverage._case_from_annotation(back)
        if case is None:
            case = next((w.case for w in words if w.pos == "NOUN" and w.case not in {None, "nomn"}), None)
        if case:
            yield ("object_case", case, case if verb is None else verb.normalized)
            if verb:
                yield ("verb_case", f"{verb.normalized}->{case}", verb.normalized)

    _PAYMENT_VERBS = {"платить", "заплатить", "выплатить", "отдавать", "отдать"}
    _SUPPORT_VERBS = {"болеть", "переживать", "заступаться", "вступаться"}
    _MOTION_VERBS = {
        "идти",
        "ходить",
        "пойти",
        "ехать",
        "ездить",
        "поехать",
        "бежать",
        "бегать",
        "побежать",
        "лететь",
        "летать",
        "полететь",
        "плыть",
        "плавать",
        "поплыть",
        "прийти",
        "приходить",
        "приехать",
        "приезжать",
        "выйти",
        "выходить",
        "войти",
        "входить",
        "зайти",
        "заходить",
        "подойти",
        "подходить",
        "проехать",
        "проезжать",
        "уйти",
        "уходить",
        "уехать",
        "уезжать",
        "принести",
        "приносить",
        "подъехать",
        "положить",
        "класть",
        "ставить",
        "поставить",
        "повесить",
        "вешать",
        "спрятаться",
        "прятаться",
        "сесть",
        "садиться",
        "бросить",
        "кинуть",
    }
    _SURFACE_VERBS = {"ходить", "гулять", "ездить", "плыть", "плавать", "бегать", "кататься"}
    _COMM_DEVICES = {"телефон", "интернет", "телевизор", "радио", "почта"}
    _MATERIALS = {
        "дерево",
        "стекло",
        "пластмасса",
        "пластик",
        "металл",
        "железо",
        "бумага",
        "кожа",
        "золото",
        "серебро",
        "керамика",
    }
    _PURPOSE_VERBS = {"копить", "откладывать", "собирать", "зарабатывать", "экономить", "беречь"}
    _TIME_NOUNS = {
        "минута",
        "час",
        "день",
        "неделя",
        "месяц",
        "год",
        "утро",
        "вечер",
        "ночь",
        "зима",
        "весна",
        "лето",
        "осень",
        "пятница",
        "суббота",
        "воскресенье",
        "время",
        "срок",
        "момент",
    }
    _CONTEXT_PREPS = {"за", "в", "на", "под", "по", "с", "из", "к", "через", "о", "об", "обо"}

    @staticmethod
    def _gender_mismatch(noun_gender: str | None, verb_gender: str | None) -> bool:
        """A nominative noun and a past verb carry different genders."""
        return bool(noun_gender and verb_gender and noun_gender != verb_gender)

    @staticmethod
    def _first(rules: tuple[tuple[bool, str], ...]) -> str:
        """The label of the first true condition; the last rule is the fallback."""
        return next(label for condition, label in rules if condition)

    @staticmethod
    def _prep_context(
        prep: str,
        case: str,
        verb_lemmas: set[str],
        noun_lemmas: set[str],
        head_noun: str | None,
    ) -> str | None:
        """Semantic usage context of a preposition phrase (None if not classified)."""
        if prep == "за":
            return Coverage._first(
                (
                    (case == "ablt", "behind-location"),
                    (bool(verb_lemmas & Coverage._PAYMENT_VERBS), "payment"),
                    (bool(verb_lemmas & Coverage._SUPPORT_VERBS), "support"),
                    (bool(verb_lemmas & Coverage._MOTION_VERBS), "behind-direction"),
                    (bool(noun_lemmas & Coverage._TIME_NOUNS), "duration"),
                    (True, "other-accusative"),
                )
            )
        if prep == "в":
            return Coverage._first(
                (
                    (case == "loct", "inside"),
                    (bool(verb_lemmas & Coverage._MOTION_VERBS), "into"),
                    (bool(noun_lemmas & Coverage._TIME_NOUNS), "time-on"),
                    (True, "other-accusative"),
                )
            )
        if prep == "на":
            return Coverage._first(
                (
                    (case == "loct", "on"),
                    (bool(verb_lemmas & Coverage._MOTION_VERBS), "onto"),
                    (bool(noun_lemmas & Coverage._TIME_NOUNS), "time-for"),
                    (bool(verb_lemmas & Coverage._PURPOSE_VERBS), "purpose"),
                    (True, "other-accusative"),
                )
            )
        if prep == "под":
            return Coverage._first(
                (
                    (case == "ablt", "under-location"),
                    (bool(noun_lemmas & Coverage._TIME_NOUNS), "around-time"),
                    (bool(verb_lemmas & Coverage._MOTION_VERBS), "under-direction"),
                    (True, "other-accusative"),
                )
            )
        if prep == "по":
            return Coverage._first(
                (
                    (case == "loct", "after"),
                    (head_noun in Coverage._COMM_DEVICES, "via-device"),
                    (bool(noun_lemmas & Coverage._TIME_NOUNS), "regular-time"),
                    (bool(verb_lemmas & Coverage._SURFACE_VERBS), "along"),
                    (True, "other-dative"),
                )
            )
        if prep == "с":
            return Coverage._first(
                (
                    (case == "gent" and bool(noun_lemmas & Coverage._TIME_NOUNS), "since"),
                    (case == "gent", "from"),
                    (True, "with"),
                )
            )
        if prep == "из":
            return Coverage._first(((bool(noun_lemmas & Coverage._MATERIALS), "made-of"), (True, "out-of")))
        if prep == "к":
            return Coverage._first(
                (
                    (bool(noun_lemmas & Coverage._TIME_NOUNS), "until"),
                    (bool(verb_lemmas & Coverage._MOTION_VERBS), "towards"),
                    (True, "other-dative"),
                )
            )
        if prep == "через":
            return Coverage._first(((bool(noun_lemmas & Coverage._TIME_NOUNS), "time-later"), (True, "through")))
        if prep in {"о", "об", "обо"}:
            return "about"
        return None

    @staticmethod
    def _noun_has_object_case(noun: Morphology.Word | None) -> bool:
        """A noun in a non-nominative case is the preposition's object."""
        return bool(noun and noun.case and noun.case != "nomn")

    @staticmethod
    def _preposition_word(
        word: Morphology.Word,
        index: int,
        words: list[Morphology.Word],
        verb_lemmas: set[str],
        noun_lemmas: set[str],
    ) -> Iterable[Feature]:
        if word.pos == "UNKN":
            yield ("unparsed", word.text, word.text)
            return
        if word.pos != "PREP":
            return
        noun = next((w for w in words[index + 1 :] if w.pos == "NOUN"), None)
        if noun is None or not Coverage._noun_has_object_case(noun):
            return
        case = noun.case
        if case is None:
            return
        yield ("prep_case", f"{word.normalized}/{case}", word.normalized)
        if word.normalized in Coverage._CONTEXT_PREPS:
            context = Coverage._prep_context(word.normalized, case, verb_lemmas, noun_lemmas, noun.normalized)
            if context:
                yield ("prep_context", f"{word.normalized}/{case}/{context}", word.normalized)

    @staticmethod
    def _preposition_features(source: FeatureInput) -> Iterable[Feature]:
        front, back, words = source.front, source.back, source.words
        del front, back
        verb_lemmas = {word.normalized for word in words if word.is_verb}
        noun_lemmas = {word.normalized for word in words if word.pos == "NOUN"}
        for index, word in enumerate(words):
            yield from Coverage._preposition_word(word, index, words, verb_lemmas, noun_lemmas)

    @staticmethod
    def _aspect_features(source: FeatureInput) -> Iterable[Feature]:
        front, back, words = source.front, source.back, source.words
        del front
        for word in words:
            if word.pos == "UNKN":
                yield ("unparsed", word.text, word.text)
            elif word.pos == "VERB":
                yield ("person", Coverage._person_combo(word), word.normalized)
        verb = Coverage._first_finite_verb(words)
        if verb:
            yield ("aspect", verb.aspect or "?", verb.normalized)
        pair_match = Coverage.PAIR_ANNOTATION.search(back)
        if pair_match:
            pair = " / ".join(part.strip() for part in pair_match.group(1).split("/"))
            yield ("pair", f"{pair}::{verb.aspect if verb and verb.aspect else '?'}", pair)
        elif verb:
            yield ("nopair", verb.normalized, verb.normalized)

    @staticmethod
    def _conditional_features(source: FeatureInput) -> Iterable[Feature]:
        front, back, words = source.front, source.back, source.words
        del front, back
        has_бы = any(w.text in {"бы", "б"} for w in words)
        has_чтобы = any(w.text == "чтобы" for w in words)
        if not (has_бы or has_чтобы):
            return
        for word in words:
            if word.pos == "UNKN":
                yield ("unparsed", word.text, word.text)
            elif word.is_past and word.is_verb:
                yield ("gender", word.gender_number, word.normalized)
                yield ("aspect", word.aspect or "?", word.normalized)

    @staticmethod
    def _position_features(source: FeatureInput) -> Iterable[Feature]:
        front, back, words = source.front, source.back, source.words
        del front, back
        for word in words:
            if word.pos == "UNKN":
                yield ("unparsed", word.text, word.text)
            elif word.pos == "VERB":
                yield ("person", Coverage._person_combo(word), word.normalized)
                yield ("verb", word.normalized, word.normalized)

    PROFILES: tuple[Profile, ...] = (
        Profile(
            name="gender",
            matchers=("Род",),
            field="back",
            expected=Expected(
                adj=EXPECTED_GENDER_COMBOS,
                noun=EXPECTED_GENDER_COMBOS,
                past=EXPECTED_GENDER_COMBOS,
            ),
            extractor=_gender_features,
        ),
        Profile(
            name="dative",
            matchers=("ChatGPT",),
            field="front",
            expected=Expected(adj_datv=EXPECTED_GENDER_COMBOS, noun_datv=EXPECTED_GENDER_COMBOS),
            extractor=_dative_features,
        ),
        Profile(
            name="motion",
            matchers=("Глаголы движения",),
            field="front",
            expected=Expected(person=EXPECTED_PERSON_COMBOS, stem=["uni", "multi"]),
            extractor=_motion_features,
        ),
        Profile(
            name="future",
            matchers=("будущее",),
            field="back",
            expected=Expected(person=EXPECTED_PERSON_COMBOS, strategy=["analytic", "synthetic"]),
            extractor=_future_features,
        ),
        Profile(
            name="reflexive",
            matchers=("Возвратные",),
            field="back",
            expected=Expected(person=EXPECTED_PERSON_COMBOS, ending=["ся", "сь"]),
            extractor=_reflexive_features,
        ),
        Profile(
            name="cases",
            matchers=("Глаголы с Падежами",),
            field="back",
            expected=Expected(object_case=["gent", "datv", "accs", "ablt", "loct"]),
            extractor=_case_features,
        ),
        Profile(
            name="prepositions",
            matchers=("Предлоги",),
            field="back",
            expected=Expected(),
            extractor=_preposition_features,
        ),
        Profile(
            name="aspect",
            matchers=("Совершенный и несовершенный вид",),
            field="back",
            expected=Expected(aspect=["perf", "impf"]),
            extractor=_aspect_features,
        ),
        Profile(
            name="conditional",
            matchers=("Условное",),
            field="back",
            expected=Expected(gender=EXPECTED_GENDER_COMBOS),
            extractor=_conditional_features,
        ),
        Profile(
            name="position",
            matchers=("Глаголы положения",),
            field="back",
            expected=Expected(person=EXPECTED_PERSON_COMBOS),
            extractor=_position_features,
        ),
    )

    @staticmethod
    def profile_for(deck_name: str) -> Profile | None:
        return next((p for p in Coverage.PROFILES if any(matcher in deck_name for matcher in p.matchers)), None)

    @dataclass
    class DeckCoverage:
        deck_name: str
        profile: str | None
        axes: dict[str, Counter[str]] = field(default_factory=dict)
        combo_notes: dict[str, dict[str, list[int]]] = field(default_factory=dict)
        lemma_combos: dict[str, dict[str, set[str]]] = field(default_factory=dict)
        expected: Any = field(default_factory=dict)
        note_combos: dict[int, list[tuple[str, str]]] = field(default_factory=dict)
        duplicates: dict[str, list[int]] = field(default_factory=dict)

        @property
        def missing(self) -> Any:
            """Expected combos absent from the deck, per axis."""
            out = Coverage.AxisCombos()
            for axis, expected in self.expected.items():
                present = set(self.axes.get(axis, {}))
                absent = [combo for combo in expected if combo not in present]
                if absent:
                    out[axis] = absent
            return out

        @property
        def thin_combos(self) -> Any:
            """Combos with exactly one source note, per axis."""
            out = Coverage.AxisCombos()
            for axis, counter in self.axes.items():
                single = [combo for combo, count in counter.items() if count == 1]
                if single:
                    out[axis] = sorted(single)
            return out

        @property
        def single_note_lemmas(self) -> Any:
            """Lemmas that appear in exactly one combination, per axis."""
            out = Coverage.AxisLemmas()
            for axis, by_lemma in self.lemma_combos.items():
                single = sorted(lemma for lemma, combos in by_lemma.items() if len(combos) == 1)
                if single:
                    out[axis] = single
            return out

    @staticmethod
    def _russian_text(front: str, back: str, field: str) -> str:
        """The Russian side: prefer the profile's field, fall back to the other
        when it holds no Cyrillic (motion notes mix directions)."""

        def has_cyrillic(text: str) -> bool:
            return any("\u0400" <= char <= "\u04ff" for char in text)

        if field == "front":
            return front if has_cyrillic(front) else back
        return back if has_cyrillic(back) else front

    @staticmethod
    def analyze_deck(deck_name: str, notes: list[Pull.Note]) -> Coverage.DeckCoverage:
        profile = Coverage.profile_for(deck_name)
        coverage = Coverage.DeckCoverage(deck_name=deck_name, profile=profile.name if profile else None)
        if profile is None:
            return coverage
        coverage.expected = {axis: list(combos) for axis, combos in profile.expected.items()}

        seen_back: dict[str, list[int]] = defaultdict(list)
        for note in notes:
            front = Morphology.clean_text(note.text("Front"))
            back = Morphology.clean_text(note.text("Back"))
            russian = Coverage._russian_text(front, back, profile.field)
            if not russian.strip():
                continue
            if back.strip():
                seen_back[back.strip()].append(note.id)
            words = Morphology.analyze(russian)
            per_note: dict[str, set[str]] = defaultdict(set)
            per_note_lemmas: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
            for axis, combo, lemma in profile.extractor(Coverage.FeatureInput(front=front, back=back, words=words)):
                per_note[axis].add(combo)
                per_note_lemmas[axis][lemma].add(combo)
            for axis, combos in per_note.items():
                counter = coverage.axes.setdefault(axis, Counter())
                combo_notes = coverage.combo_notes.setdefault(axis, {})
                for combo in combos:
                    counter[combo] += 1
                    combo_notes.setdefault(combo, []).append(note.id)
                    coverage.note_combos.setdefault(note.id, []).append((axis, combo))
            for axis, by_lemma in per_note_lemmas.items():
                lemma_combos = coverage.lemma_combos.setdefault(axis, {})
                for lemma, combos in by_lemma.items():
                    lemma_combos.setdefault(lemma, set()).update(combos)
        coverage.duplicates = {text: ids for text, ids in seen_back.items() if len(ids) > 1}
        return coverage
