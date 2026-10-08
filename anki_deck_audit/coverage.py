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

from anki_deck_audit.morph import Word, analyze, clean_text
from anki_deck_audit.pull import Note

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

AxisFunction = Callable[[str, str, list[Word]], Iterable[Feature]]


@dataclass(frozen=True)
class Profile:
    name: str
    matchers: tuple[str, ...]
    field: str  # "front" or "back" — which Anki field holds the Russian
    expected: dict[str, list[str]]
    extractor: AxisFunction


def _case_from_annotation(text: str) -> str | None:
    match = LAZY_CASE_FROM_NOTE.search(text)
    if not match:
        return None
    lowered = match.group(1).lower()
    for name, code in _CASE_NAME_TO_CODE.items():
        if name in lowered:
            return code
    return None


def _first_finite_verb(words: Sequence[Word]) -> Word | None:
    return next((w for w in words if w.pos == "VERB"), None)


def _gender_features(front: str, back: str, words: list[Word]) -> Iterable[Feature]:
    del front, back
    for word in words:
        if word.pos == "UNKN":
            yield ("unparsed", word.text, word.text)
        elif word.is_adjective:
            yield ("adj", word.gender_number, word.normalized)
        elif word.pos == "NOUN" and (word.gender is not None or word.number == "plur"):
            yield ("noun", word.gender_number, word.normalized)
        elif word.is_past and word.is_verb:
            yield ("past", word.gender_number, word.normalized)
    noun_gender = next((w.gender for w in words if w.pos == "NOUN" and w.case == "nomn" and w.gender), None)
    verb_gender = next((w.gender for w in words if w.is_past and w.is_verb and w.gender), None)
    if noun_gender and verb_gender and noun_gender != verb_gender:
        yield ("mismatch", f"{noun_gender}->{verb_gender}", "agreement")


def _dative_features(front: str, back: str, words: list[Word]) -> Iterable[Feature]:
    del back
    dative_nouns = [w for w in words if w.pos == "NOUN" and w.case == "datv" and w.gender]
    for index, word in enumerate(words):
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
    if not dative_nouns:
        return
    preps = {w.normalized for w in words if w.pos == "PREP"}
    if "к" in preps:
        yield ("construction", "к+dat", "к")
        return
    if "по" in preps:
        yield ("construction", "по+dat", "по")
        return
    normals = {w.normalized for w in words}
    if "лет" in normals:
        yield ("construction", "dat+age", "лет")
    elif normals & _IMPERSONAL_EXPERIENCER:
        yield ("construction", "dat+impersonal", "predicate")
    else:
        yield ("construction", "dat+recipient", "verb")
    del front


def _person_combo(word: Word) -> str:
    if word.person:
        return word.person_number
    if word.is_past:
        return f"past:{word.gender_number}"
    return f"{word.tense or '?'}/?"


def _motion_features(front: str, back: str, words: list[Word]) -> Iterable[Feature]:
    for word in words:
        if word.pos == "UNKN":
            yield ("unparsed", word.text, word.text)
        elif word.pos == "VERB":
            yield ("person", _person_combo(word), word.normalized)
            yield ("verb", word.normalized, word.normalized)
    match = STEM_ANNOTATION.search(back)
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


def _future_features(front: str, back: str, words: list[Word]) -> Iterable[Feature]:
    del front, back
    for index, word in enumerate(words):
        if word.pos == "UNKN":
            yield ("unparsed", word.text, word.text)
        elif word.pos == "VERB" and word.tense == "futr":
            yield ("person", _person_combo(word), word.normalized)
            next_word = words[index + 1] if index + 1 < len(words) else None
            strategy = (
                "analytic"
                if word.normalized == "быть" and next_word and next_word.pos == "INFN"
                else "synthetic"
            )
            yield ("strategy", strategy, word.normalized)
            yield ("verb", word.normalized, word.normalized)


def _reflexive_features(front: str, back: str, words: list[Word]) -> Iterable[Feature]:
    del front, back
    for word in words:
        if word.pos == "UNKN":
            yield ("unparsed", word.text, word.text)
        elif word.is_verb and word.text.endswith(("ся", "сь")):
            yield ("person", _person_combo(word), word.normalized)
            yield ("ending", word.text[-2:], word.normalized)
            yield ("verb", word.normalized, word.normalized)
        elif word.is_verb:
            yield ("nonreflexive", word.normalized, word.normalized)


def _case_features(front: str, back: str, words: list[Word]) -> Iterable[Feature]:
    del front
    for word in words:
        if word.pos == "UNKN":
            yield ("unparsed", word.text, word.text)
        elif word.pos == "VERB":
            yield ("person", _person_combo(word), word.normalized)
            yield ("verb", word.normalized, word.normalized)
    verb = _first_finite_verb(words)
    case = _case_from_annotation(back)
    if case is None:
        case = next((w.case for w in words if w.pos == "NOUN" and w.case not in {None, "nomn"}), None)
    if case:
        yield ("object_case", case, case if verb is None else verb.normalized)
        if verb:
            yield ("verb_case", f"{verb.normalized}->{case}", verb.normalized)


_PAYMENT_VERBS = {"платить", "заплатить", "выплатить", "отдавать", "отдать"}
_SUPPORT_VERBS = {"болеть", "переживать", "заступаться", "вступаться"}
_MOTION_VERBS = {
    "идти", "ходить", "пойти", "ехать", "ездить", "поехать", "бежать", "бегать",
    "побежать", "лететь", "летать", "полететь", "плыть", "плавать", "поплыть",
    "прийти", "приходить", "приехать", "приезжать", "выйти", "выходить", "войти",
    "входить", "зайти", "заходить", "подойти", "подходить", "проехать", "проезжать",
    "уйти", "уходить", "уехать", "уезжать", "принести", "приносить", "подъехать",
    "положить", "класть", "ставить", "поставить", "повесить", "вешать",
    "спрятаться", "прятаться", "сесть", "садиться", "бросить", "кинуть",
}
_SURFACE_VERBS = {"ходить", "гулять", "ездить", "плыть", "плавать", "бегать", "кататься"}
_COMM_DEVICES = {"телефон", "интернет", "телевизор", "радио", "почта"}
_MATERIALS = {
    "дерево", "стекло", "пластмасса", "пластик", "металл", "железо",
    "бумага", "кожа", "золото", "серебро", "керамика",
}
_PURPOSE_VERBS = {"копить", "откладывать", "собирать", "зарабатывать", "экономить", "беречь"}
_TIME_NOUNS = {
    "минута", "час", "день", "неделя", "месяц", "год", "утро", "вечер", "ночь",
    "зима", "весна", "лето", "осень", "пятница", "суббота", "воскресенье",
    "время", "срок", "момент",
}
_CONTEXT_PREPS = {"за", "в", "на", "под", "по", "с", "из", "к", "через", "о", "об", "обо"}


def _prep_context(
    prep: str,
    case: str,
    verb_lemmas: set[str],
    noun_lemmas: set[str],
    head_noun: str | None,
) -> str | None:
    """Semantic usage context of a preposition phrase (None if not classified)."""
    if prep == "за":
        if case == "ablt":
            return "behind-location"
        if verb_lemmas & _PAYMENT_VERBS:
            return "payment"
        if verb_lemmas & _SUPPORT_VERBS:
            return "support"
        if verb_lemmas & _MOTION_VERBS:
            return "behind-direction"
        if noun_lemmas & _TIME_NOUNS:
            return "duration"
        return "other-accusative"
    if prep == "в":
        if case == "loct":
            return "inside"
        if verb_lemmas & _MOTION_VERBS:
            return "into"
        if noun_lemmas & _TIME_NOUNS:
            return "time-on"
        return "other-accusative"
    if prep == "на":
        if case == "loct":
            return "on"
        if verb_lemmas & _MOTION_VERBS:
            return "onto"
        if noun_lemmas & _TIME_NOUNS:
            return "time-for"
        if verb_lemmas & _PURPOSE_VERBS:
            return "purpose"
        return "other-accusative"
    if prep == "под":
        if case == "ablt":
            return "under-location"
        if noun_lemmas & _TIME_NOUNS:
            return "around-time"
        if verb_lemmas & _MOTION_VERBS:
            return "under-direction"
        return "other-accusative"
    if prep == "по":
        if case == "loct":
            return "after"
        if head_noun in _COMM_DEVICES:
            return "via-device"
        if noun_lemmas & _TIME_NOUNS:
            return "regular-time"
        if verb_lemmas & _SURFACE_VERBS:
            return "along"
        return "other-dative"
    if prep == "с":
        if case == "gent":
            return "since" if noun_lemmas & _TIME_NOUNS else "from"
        return "with"
    if prep == "из":
        return "made-of" if noun_lemmas & _MATERIALS else "out-of"
    if prep == "к":
        if noun_lemmas & _TIME_NOUNS:
            return "until"
        if verb_lemmas & _MOTION_VERBS:
            return "towards"
        return "other-dative"
    if prep == "через":
        return "time-later" if noun_lemmas & _TIME_NOUNS else "through"
    if prep in {"о", "об", "обо"}:
        return "about"
    return None


def _preposition_features(front: str, back: str, words: list[Word]) -> Iterable[Feature]:
    del front, back
    verb_lemmas = {word.normalized for word in words if word.is_verb}
    noun_lemmas = {word.normalized for word in words if word.pos == "NOUN"}
    for index, word in enumerate(words):
        if word.pos == "UNKN":
            yield ("unparsed", word.text, word.text)
        elif word.pos == "PREP":
            noun = next((w for w in words[index + 1 :] if w.pos == "NOUN"), None)
            if noun and noun.case and noun.case != "nomn":
                yield ("prep_case", f"{word.normalized}/{noun.case}", word.normalized)
                if word.normalized in _CONTEXT_PREPS:
                    context = _prep_context(
                        word.normalized, noun.case, verb_lemmas, noun_lemmas, noun.normalized
                    )
                    if context:
                        yield (
                            "prep_context",
                            f"{word.normalized}/{noun.case}/{context}",
                            word.normalized,
                        )


def _aspect_features(front: str, back: str, words: list[Word]) -> Iterable[Feature]:
    del front
    for word in words:
        if word.pos == "UNKN":
            yield ("unparsed", word.text, word.text)
        elif word.pos == "VERB":
            yield ("person", _person_combo(word), word.normalized)
    verb = _first_finite_verb(words)
    if verb:
        yield ("aspect", verb.aspect or "?", verb.normalized)
    pair_match = PAIR_ANNOTATION.search(back)
    if pair_match:
        pair = " / ".join(part.strip() for part in pair_match.group(1).split("/"))
        yield ("pair", f"{pair}::{verb.aspect if verb and verb.aspect else '?'}", pair)
    elif verb:
        yield ("nopair", verb.normalized, verb.normalized)


def _conditional_features(front: str, back: str, words: list[Word]) -> Iterable[Feature]:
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


def _position_features(front: str, back: str, words: list[Word]) -> Iterable[Feature]:
    del front, back
    for word in words:
        if word.pos == "UNKN":
            yield ("unparsed", word.text, word.text)
        elif word.pos == "VERB":
            yield ("person", _person_combo(word), word.normalized)
            yield ("verb", word.normalized, word.normalized)


PROFILES: tuple[Profile, ...] = (
    Profile(
        "gender",
        ("Род",),
        "back",
        {
            "adj": EXPECTED_GENDER_COMBOS,
            "noun": EXPECTED_GENDER_COMBOS,
            "past": EXPECTED_GENDER_COMBOS,
        },
        _gender_features,
    ),
    Profile(
        "dative",
        ("ChatGPT",),
        "front",
        {"adj_datv": EXPECTED_GENDER_COMBOS, "noun_datv": EXPECTED_GENDER_COMBOS},
        _dative_features,
    ),
    Profile(
        "motion",
        ("Глаголы движения",),
        "front",
        {"person": EXPECTED_PERSON_COMBOS, "stem": ["uni", "multi"]},
        _motion_features,
    ),
    Profile(
        "future",
        ("будущее",),
        "back",
        {"person": EXPECTED_PERSON_COMBOS, "strategy": ["analytic", "synthetic"]},
        _future_features,
    ),
    Profile(
        "reflexive",
        ("Возвратные",),
        "back",
        {"person": EXPECTED_PERSON_COMBOS, "ending": ["ся", "сь"]},
        _reflexive_features,
    ),
    Profile(
        "cases",
        ("Глаголы с Падежами",),
        "back",
        {"object_case": ["gent", "datv", "accs", "ablt", "loct"]},
        _case_features,
    ),
    Profile("prepositions", ("Предлоги",), "back", {}, _preposition_features),
    Profile("aspect", ("Совершенный и несовершенный вид",), "back", {"aspect": ["perf", "impf"]}, _aspect_features),
    Profile("conditional", ("Условное",), "back", {"gender": EXPECTED_GENDER_COMBOS}, _conditional_features),
    Profile("position", ("Глаголы положения",), "back", {"person": EXPECTED_PERSON_COMBOS}, _position_features),
)


def profile_for(deck_name: str) -> Profile | None:
    return next((p for p in PROFILES if any(matcher in deck_name for matcher in p.matchers)), None)


@dataclass
class DeckCoverage:
    deck_name: str
    profile: str | None
    axes: dict[str, Counter[str]] = field(default_factory=dict)
    combo_notes: dict[str, dict[str, list[int]]] = field(default_factory=dict)
    lemma_combos: dict[str, dict[str, set[str]]] = field(default_factory=dict)
    expected: dict[str, list[str]] = field(default_factory=dict)
    note_combos: dict[int, list[tuple[str, str]]] = field(default_factory=dict)
    duplicates: dict[str, list[int]] = field(default_factory=dict)

    @property
    def missing(self) -> dict[str, list[str]]:
        """Expected combos absent from the deck, per axis."""
        out: dict[str, list[str]] = {}
        for axis, expected in self.expected.items():
            present = set(self.axes.get(axis, {}))
            absent = [combo for combo in expected if combo not in present]
            if absent:
                out[axis] = absent
        return out

    @property
    def thin_combos(self) -> dict[str, list[str]]:
        """Combos with exactly one source note, per axis."""
        out: dict[str, list[str]] = {}
        for axis, counter in self.axes.items():
            single = [combo for combo, count in counter.items() if count == 1]
            if single:
                out[axis] = sorted(single)
        return out

    @property
    def single_note_lemmas(self) -> dict[str, list[str]]:
        """Lemmas that appear in exactly one combination, per axis."""
        out: dict[str, list[str]] = {}
        for axis, by_lemma in self.lemma_combos.items():
            single = sorted(lemma for lemma, combos in by_lemma.items() if len(combos) == 1)
            if single:
                out[axis] = single
        return out


def _russian_text(front: str, back: str, field: str) -> str:
    """The Russian side: prefer the profile's field, fall back to the other
    when it holds no Cyrillic (motion notes mix directions)."""
    def has_cyrillic(text: str) -> bool:
        return any("\u0400" <= char <= "\u04ff" for char in text)

    if field == "front":
        return front if has_cyrillic(front) else back
    return back if has_cyrillic(back) else front


def analyze_deck(deck_name: str, notes: list[Note]) -> DeckCoverage:
    profile = profile_for(deck_name)
    coverage = DeckCoverage(deck_name=deck_name, profile=profile.name if profile else None)
    if profile is None:
        return coverage
    coverage.expected = {axis: list(combos) for axis, combos in profile.expected.items()}

    seen_back: dict[str, list[int]] = defaultdict(list)
    for note in notes:
        front = clean_text(note.text("Front"))
        back = clean_text(note.text("Back"))
        russian = _russian_text(front, back, profile.field)
        if not russian.strip():
            continue
        if back.strip():
            seen_back[back.strip()].append(note.id)
        words = analyze(russian)
        per_note: dict[str, set[str]] = defaultdict(set)
        per_note_lemmas: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        for axis, combo, lemma in profile.extractor(front, back, words):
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