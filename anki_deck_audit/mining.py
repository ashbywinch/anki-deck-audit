"""Sentence Mining → vocabulary candidates.

The Sentence Mining deck records a sentence because the owner did not know a
word in it.  This module answers the only question that matters before a
card is written: *is that word already adequately covered by the vocabulary
deck?*  It is pure analysis — no Anki writes, no network.

The rules are the owner's, not a heuristic:

* A word card with ``interval >= 200`` days is known; below that it is weak.
* A lemma with no exact headword is covered only when the *actual* lemma
  appears in at least two distinct example sentences on cards for a related
  headword (aspect partner or same root).  One example is memorised as a
  fixed expression, not as the word.
* Pronouns, determiners, names, and function words are not vocabulary.
* Candidates are deduplicated by lemma; each lemma gets one note.

The output is a reviewable artifact.  Nothing here writes to Anki.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from anki_deck_audit.dictionary import Dictionary, strip_marks
from anki_deck_audit.morph import analyzer, clean_text, lemma
from anki_deck_audit.pull import DeckSnapshot

KNOWN_DAYS = 200
CONTENT_POS = frozenset({"NOUN", "ADJF", "ADJS", "VERB", "INFN", "PRTF", "ADVB"})
PRONOUN_POS = frozenset({"NPRO"})
NAME_GRAMMEMES = frozenset({"Name", "Surn", "Patr", "Geox", "Orgn"})
FUNCTION_GRAMMEMES = frozenset({"Apro", "Anum", "Abbr", "Fixd"})
FUNCTION_LEMMAS = frozenset(
    {
        "это", "мой", "твой", "свой", "ваш", "наш", "его", "её", "их", "весь",
        "какой", "какой-то", "какой-нибудь", "каждый", "сам", "самый", "другой",
        "много", "надо", "можно", "нельзя", "нужно", "очень", "уже", "ещё",
        "здесь", "там", "теперь", "тогда", "всегда", "никогда", "часто",
        "только", "даже", "вот", "как", "так", "потому", "поэтому", "почему",
        "где", "куда", "когда", "откуда", "насколько", "пока", "назад", "есть",
        "быть", "был", "была", "было", "были", "который", "чей", "некоторый",
        "несколько", "столько", "сколько", "ничего", "никто", "всё", "все",
        "этот", "тот", "такой", "один", "одна", "одно", "два", "три", "четыре",
        "пять", "шесть", "семь", "восемь", "девять", "десять", "кто", "что",
        "чтобы", "если", "или", "но", "а", "и", "в", "во", "на", "с", "со",
        "к", "ко", "по", "о", "об", "от", "до", "из", "за", "под", "над",
        "при", "про", "для", "без", "через", "между", "около", "после",
        "перед", "вместо", "кроме", "также", "тоже", "ли", "же", "бы", "ведь",
        "мол", "де", "нет", "да", "ну", "ой", "ах", "ох", "увы", "ладно",
        "привет", "спасибо", "пожалуйста", "извините", "простите", "давай",
        "давайте", "сейчас", "тут", "иначе", "потом", "столь", "угодно",
    }
)
FUNCTION_ADVERBS = frozenset(
    {
        "очень", "уже", "ещё", "здесь", "там", "теперь", "тогда", "всегда",
        "никогда", "часто", "только", "даже", "вот", "как", "так", "потому",
        "поэтому", "почему", "где", "куда", "когда", "откуда", "насколько",
        "пока", "назад", "довольно", "почти", "вполне", "совсем", "вдруг",
        "опять", "снова", "вместе", "рядом", "далеко", "близко", "высоко",
        "низко", "хорошо", "плохо", "быстро", "медленно", "громко", "тихо",
        "легко", "трудно", "весело", "грустно", "холодно", "жарко", "темно",
        "светло", "ясно", "понятно", "непонятно", "приятно", "удивительно",
        "страшно", "смешно", "интересно", "важно", "нужно", "можно",
        "нельзя", "достаточно", "наверное", "наверняка", "вероятно",
        "возможно", "конечно", "разумеется", "кстати", "похоже", "просто",
        "обычно", "ежедневно", "давным-давно", "взамен", "всерьёз", "наизусть",
    }
)
SENTENCE_EXAMPLES = ("First Exs", "Second Exs", "Third Exs", "Fourth Exs")
SENTENCE_TRANSLATIONS = ("First Tra", "Second Tra", "Third Tra", "Fourth Tra")
_ACUTE_RE = re.compile("\u0301")
_TOKEN_RE = re.compile(r"[А-Яа-яЁё]+(?:-[А-Яа-яЁё]+)*")
_LOOKALIKES = str.maketrans("aeopcxykmt", "аеорсхукмт")
_EPSILON = 1e-9


@dataclass(frozen=True)
class Reading:
    """One pymorphy3 parse of a token, with the lemma the owner must know."""

    lemma: str
    pos: str
    gender: str | None
    number: str | None
    case: str | None
    tense: str | None
    person: str | None
    aspect: str | None
    score: float
    grammemes: frozenset[str]


@dataclass(frozen=True)
class HeadwordNote:
    """One vocabulary note, with the surface forms it actually owns.

    Exact matching uses these forms, not a lemma index: ``мо́жет`` (adverb)
    and ``мочь`` (verb) share the lemma ``мочь``, and ``дорого́й``
    (adjective) and ``доро́га`` (noun) share several short forms.  A note
    covers a candidate only when a mined form is in *that note's* paradigm
    and its tag matches the candidate's part of speech.
    """

    note_id: int
    lemma: str
    surface: str
    word: str
    tag: str
    meaning: str
    interval: int | None
    reps: int
    lapses: int
    queue: int | None
    examples: tuple[str, ...]
    forms: frozenset[str]

    @property
    def known(self) -> bool:
        return self.interval is not None and self.interval >= KNOWN_DAYS

    @property
    def free_slots(self) -> int:
        return min(3, max(0, 4 - len(self.examples)))


@dataclass(frozen=True)
class HeadwordGroup:
    """Every note for one lemma — used for related-example coverage."""

    lemma: str
    notes: tuple[HeadwordNote, ...]
    examples: tuple[str, ...]
    example_lemmas: frozenset[str]

    @property
    def best(self) -> HeadwordNote:
        return max(self.notes, key=lambda note: (note.interval or -1, note.reps))

    @property
    def known(self) -> bool:
        return self.best.known

    @property
    def word(self) -> str:
        return self.best.word

    @property
    def tag(self) -> str:
        return self.best.tag

    @property
    def meaning(self) -> str:
        return self.best.meaning


@dataclass(frozen=True)
class HeadwordIndex:
    """The vocabulary deck indexed both by lemma and by surface form."""

    notes: tuple[HeadwordNote, ...]
    by_form: dict[str, tuple[HeadwordNote, ...]]
    by_lemma: dict[str, HeadwordGroup]


@dataclass(frozen=True)
class Evidence:
    """One mined sentence that contains a candidate lemma."""

    mining_note_id: int
    ru: str
    en: str
    form: str
    candidates: int
    chars: int
    words: int

    @property
    def is_sentence(self) -> bool:
        return self.words >= 2

    @property
    def score(self) -> tuple[int, int, int, int]:
        """Lower is better: a real sentence, then fewest other unknowns."""
        return (0 if self.is_sentence else 1, self.candidates, self.chars, self.mining_note_id)


@dataclass(frozen=True)
class Candidate:
    """One lemma that needs a vocabulary note, with its evidence."""

    lemma: str
    word: str
    pos: str
    gender: str | None
    tag: str
    meaning: str
    classification: str  # WEAK | GAP
    note_ids: tuple[int, ...]
    interval: int | None
    reps: int
    lapses: int
    queue: int | None
    related: tuple[str, ...]
    evidence: tuple[Evidence, ...]
    best: Evidence
    needs_authored_first: bool
    existing_examples: int = 0
    free_slots: int = 4
    target_note_id: int | None = None

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> Candidate:
        def evidence(item: dict[str, Any]) -> Evidence:
            return Evidence(
                mining_note_id=int(item["mining_note_id"]),
                ru=str(item["ru"]),
                en=str(item["en"]),
                form=str(item["form"]),
                candidates=int(item["candidates"]),
                chars=int(item["chars"]),
                words=int(item["words"]),
            )

        card = payload.get("card", {})
        note_ids = tuple(int(value) for value in payload.get("note_ids", []))
        target = payload.get("target_note_id")
        return cls(
            lemma=str(payload["lemma"]),
            word=str(payload["word"]),
            pos=str(payload["pos"]),
            gender=payload.get("gender"),
            tag=str(payload["tag"]),
            meaning=str(payload["meaning"]),
            classification=str(payload["classification"]),
            note_ids=note_ids,
            interval=card.get("interval"),
            reps=int(card.get("reps", 0)),
            lapses=int(card.get("lapses", 0)),
            queue=card.get("queue"),
            related=tuple(str(value) for value in payload.get("related", [])),
            evidence=tuple(evidence(item) for item in payload.get("evidence", [])),
            best=evidence(payload["best"]),
            needs_authored_first=bool(payload.get("needs_authored_first", False)),
            existing_examples=int(payload.get("existing_examples", 0)),
            free_slots=int(payload.get("free_slots", 4)),
            target_note_id=int(target) if target is not None else None,
        )

    def to_payload(self) -> dict[str, Any]:
        return {
            "lemma": self.lemma,
            "word": self.word,
            "pos": self.pos,
            "gender": self.gender,
            "tag": self.tag,
            "meaning": self.meaning,
            "classification": self.classification,
            "note_ids": list(self.note_ids),
            "target_note_id": self.target_note_id,
            "card": {
                "interval": self.interval,
                "reps": self.reps,
                "lapses": self.lapses,
                "queue": self.queue,
            },
            "related": list(self.related),
            "needs_authored_first": self.needs_authored_first,
            "existing_examples": self.existing_examples,
            "free_slots": self.free_slots,
            "best": {
                "mining_note_id": self.best.mining_note_id,
                "ru": self.best.ru,
                "en": self.best.en,
                "form": self.best.form,
                "candidates": self.best.candidates,
                "chars": self.best.chars,
                "words": self.best.words,
            },
            "evidence": [
                {
                    "mining_note_id": item.mining_note_id,
                    "ru": item.ru,
                    "en": item.en,
                    "form": item.form,
                    "candidates": item.candidates,
                    "chars": item.chars,
                    "words": item.words,
                }
                for item in self.evidence
            ],
        }


@dataclass(frozen=True)
class MiningAnalysis:
    candidates: tuple[Candidate, ...]
    headwords: HeadwordIndex
    stats: dict[str, Any]

    def payload(self, *, source: dict[str, Any]) -> dict[str, Any]:
        return {
            "source": source,
            "stats": self.stats,
            "candidates": [candidate.to_payload() for candidate in self.candidates],
        }


def normalize_token(token: str) -> str:
    """Repair Latin lookalikes and drop stress marks before parsing."""
    return _ACUTE_RE.sub("", token).translate(_LOOKALIKES).lower()


def tokenize(text: str) -> list[str]:
    """Cyrillic tokens in written order, original case preserved."""
    return _TOKEN_RE.findall(_ACUTE_RE.sub("", text.translate(_LOOKALIKES)))


def _reading(parse: Any) -> Reading:
    tag = parse.tag
    return Reading(
        lemma=parse.normal_form,
        pos=str(tag.POS),
        gender=tag.gender,
        number=tag.number,
        case=tag.case,
        tense=tag.tense,
        person=tag.person,
        aspect=tag.aspect,
        score=parse.score,
        grammemes=frozenset(str(gram) for gram in tag.grammemes),
    )


def content_reading(token: str) -> Reading | None:
    """The content-word reading of one token, or ``None`` for function words.

    Pymorphy tags demonstratives (``этот``, ``весь``, ``такой``) as
    adjectives and a lowercase surname (``волков``) as a proper noun.  The
    first reading wins; a content reading only overrides it on a score tie
    (``правда`` is PRCL and NOUN at the same score), and a lowercase
    name-looking token falls back to its common-noun reading.
    """
    parses = analyzer().parse(strip_marks(normalize_token(token)))
    if not parses:
        return None
    best = _reading(parses[0])
    capitalized = token[:1].isupper()

    def function(reading: Reading) -> bool:
        if reading.pos not in CONTENT_POS:
            return True
        if reading.pos in PRONOUN_POS or reading.grammemes & FUNCTION_GRAMMEMES:
            return True
        return bool(reading.grammemes & NAME_GRAMMEMES)

    if not function(best):
        return best
    if best.grammemes & NAME_GRAMMEMES and not capitalized:
        for parse in parses[1:]:
            reading = _reading(parse)
            if reading.pos in CONTENT_POS and not function(reading):
                return reading
    # A function reading that ties with a content reading is ambiguous
    # (правда: particle vs noun).  Prefer the content reading.
    tied = [
        _reading(parse)
        for parse in parses
        if parse.score >= best.score - _EPSILON
        and _reading(parse).pos in CONTENT_POS
        and not function(_reading(parse))
    ]
    if tied:
        return tied[0]
    return None


def headword_lemmas(word_field: str) -> tuple[str, ...]:
    """Every lemma a ``Word`` field represents (comma-separated homographs)."""
    from anki_deck_audit.morph import lemma as morph_lemma

    lemmas: list[str] = []
    for part in re.split(r"[,;/]", word_field):
        for token in tokenize(part):
            value = morph_lemma(token)
            if value and value not in lemmas:
                lemmas.append(value)
    return tuple(lemmas)


FUNCTION_TAGS = frozenset({"adv", "part", "prep", "conj", "interj", "num", "pron"})


def headword_lemma(word_field: str, tag: str) -> str:
    """The lemma of a ``Word`` field, using the deck tag to pick the lexeme.

    ``влюблённый`` tagged ``a`` must resolve to the adjective, not the verb
    ``влюбить``; a function-tagged word is its own lemma.
    """
    tag = tag.strip()
    for part in re.split(r"[,;/]", word_field):
        for token in tokenize(part):
            if tag in FUNCTION_TAGS:
                return normalize_token(token)
            parse = _best_parse_for_tag(token, tag)
            if parse is not None:
                return parse.normal_form
    return ""


def _tag_positions(tag: str) -> frozenset[str]:
    """The pymorphy POS values that make a note's deck tag meaningful."""
    tag = tag.strip()
    if tag in {"nm", "nf", "nn", "nc", "n-", "n"}:
        return frozenset({"NOUN"})
    if tag == "v":
        return frozenset({"INFN", "VERB", "PRTF", "GRND"})
    if tag in {"a", "a, n-"}:
        return frozenset({"ADJF", "ADJS"})
    if tag == "adv":
        return frozenset({"ADVB"})
    return frozenset()


def _best_parse_for_tag(word: str, tag: str) -> Any | None:
    """Prefer the parse whose POS the note's tag describes.

    ``дорого́й`` tagged ``a`` must parse as the adjective, not as a form of
    the noun ``дорога``; ``мо́жет`` tagged ``adv`` is the adverb, not the verb
    ``мочь``.
    """
    parses = analyzer().parse(strip_marks(word))
    preferred = _tag_positions(tag)
    for parse in parses:
        if str(parse.tag.POS) in preferred:
            return parse
    return parses[0] if parses else None


def _note_forms(word_field: str, tag: str) -> tuple[frozenset[str], str, str]:
    """Surface forms, the lemma, and the display surface of one note."""
    forms: set[str] = set()
    value = ""
    surfaces: list[str] = []
    for part in re.split(r"[,;/]", word_field):
        for token in tokenize(part):
            surface = normalize_token(token)
            if not surface:
                continue
            surfaces.append(surface)
            forms.add(surface)
            parse = _best_parse_for_tag(surface, tag)
            if parse is None:
                value = value or surface
                continue
            value = value or parse.normal_form
            if tag.strip() in {"nm", "nf", "nn", "nc", "n-", "n", "v", "a", "a, n-"}:
                forms.update(normalize_token(form.word) for form in parse.lexeme)
    return frozenset(forms), value, " ".join(surfaces)


def _card_state(snapshot: DeckSnapshot, note_id: int) -> tuple[int | None, int, int, int | None]:
    cards = [card for card in snapshot.cards_for_note(note_id) if card.ord in (0, 1)]
    if not cards:
        return None, 0, 0, None
    card = max(cards, key=lambda item: item.interval)
    return card.interval, card.reps, card.lapses, card.queue


def headword_index(snapshot: DeckSnapshot) -> HeadwordIndex:
    """Index every vocabulary note by its own word forms and by lemma.

    Duplicate notes for one lemma are kept separate: a known ``мочь`` note
    must not be hidden by an adverb ``мо́жет`` note that happens to share the
    lemma.  The lemma groups exist only for the related-example coverage rule.
    """
    notes: list[HeadwordNote] = []
    by_form: dict[str, list[HeadwordNote]] = {}
    grouped: dict[str, list[HeadwordNote]] = {}
    for note in snapshot.notes:
        word_field = note.text("Word")
        tag = note.text("Tag")
        forms, value, surface = _note_forms(word_field, tag)
        if not forms or not value:
            continue
        note_examples = tuple(
            clean_text(note.text(field)).strip()
            for field in SENTENCE_EXAMPLES
            if clean_text(note.text(field)).strip()
        )
        interval, reps, lapses, queue = _card_state(snapshot, note.id)
        headword = HeadwordNote(
            note_id=note.id,
            lemma=value,
            surface=surface,
            word=word_field,
            tag=tag,
            meaning=note.text("Meaning"),
            interval=interval,
            reps=reps,
            lapses=lapses,
            queue=queue,
            examples=note_examples,
            forms=forms,
        )
        notes.append(headword)
        for form in forms:
            by_form.setdefault(form, []).append(headword)
        grouped.setdefault(value, []).append(headword)

    by_lemma: dict[str, HeadwordGroup] = {}
    for value, group_notes in grouped.items():
        group_examples: list[str] = []
        example_lemmas: set[str] = set()
        for headword in group_notes:
            group_examples.extend(headword.examples)
            for example in headword.examples:
                example_lemmas.update(lemma(token) for token in tokenize(example))
        by_lemma[value] = HeadwordGroup(
            lemma=value,
            notes=tuple(group_notes),
            examples=tuple(group_examples),
            example_lemmas=frozenset(example_lemmas),
        )
    return HeadwordIndex(
        notes=tuple(notes),
        by_form={form: tuple(items) for form, items in by_form.items()},
        by_lemma=by_lemma,
    )


def _tag_matches(tag: str, pos: str) -> bool:
    """Whether an existing note's deck tag belongs to the candidate's POS."""
    tag = tag.strip()
    if tag in {"nm", "nf", "nn", "nc", "n-", "n"}:
        return pos == "NOUN"
    if tag == "v":
        return pos in {"VERB", "INFN", "PRTF", "GRND"}
    if tag == "a":
        return pos in {"ADJF", "ADJS"}
    if tag == "a, n-":
        return pos in {"ADJF", "ADJS", "NOUN"}
    if tag == "adv":
        return pos == "ADVB"
    return False


def _matching_headwords(
    value: str, items: list[Evidence], index: HeadwordIndex, pos: str
) -> tuple[HeadwordNote, ...]:
    """Notes that actually own a form found in the mined sentence.

    The tag filter keeps the verb ``мочь`` apart from the adverb ``мо́жет``
    and the noun ``доро́га`` apart from the short adjective ``дорого́й``.  A
    lemma match wins over a mere form match when both exist, so a genitive
    ``вина`` resolves to ``вина́`` (fault), not ``вино́`` (wine).
    """
    forms = {normalize_token(item.form) for item in items}
    forms.add(value)
    found: dict[int, HeadwordNote] = {}
    for form in forms:
        for note in index.by_form.get(form, ()):
            # A function-tagged note still covers a word it spells exactly
            # (пра́вда tagged part, but the noun is the same string).  A
            # different surface (дава́й vs давать) does not.
            if _tag_matches(note.tag, pos) or (
                note.surface == value and note.lemma == value
            ):
                found[note.note_id] = note
    matches = list(found.values())
    preferred = [note for note in matches if note.lemma == value]
    return tuple(preferred or matches)


def _strongest(matches: tuple[HeadwordNote, ...]) -> HeadwordNote:
    return max(matches, key=lambda note: (note.interval or -1, note.reps))


def _target_note(matches: tuple[HeadwordNote, ...]) -> HeadwordNote:
    """The note to amend: a free-slot note first, then the weakest one."""
    with_slots = [note for note in matches if note.free_slots > 0]
    pool = with_slots or list(matches)
    return min(pool, key=lambda note: (note.interval or 0, -note.free_slots, note.note_id))


def _common_prefix(left: str, right: str) -> int:
    length = 0
    for one, two in zip(left, right, strict=False):
        if one != two:
            break
        length += 1
    return length


# Verb prefixes are the main source of false "same root" matches: привести
# and привет share five letters but not a root.  Strip one prefix, then
# require a four-letter stem match.  Nouns/adjectives keep their stem.
_VERB_PREFIXES = (
    "недо", "пере", "при", "про", "пре", "вы", "за", "на", "от", "до", "раз",
    "рас", "из", "ис", "под", "над", "об", "обо", "воз", "вос", "низ", "нис",
    "пред", "без", "бес", "вз", "вс", "по", "со", "у", "с", "в", "о",
)


def _relation_stem(value: str, *, is_verb: bool) -> str:
    if not is_verb:
        return value
    for prefix in _VERB_PREFIXES:
        if value.startswith(prefix) and len(value) - len(prefix) >= 3:
            return value[len(prefix):]
    return value


def related_headwords(
    value: str,
    headwords: dict[str, HeadwordGroup],
    dictionary: Dictionary,
    *,
    is_verb: bool = False,
) -> tuple[str, ...]:
    """Headwords that share the word's root: aspect partner or same stem."""
    related: set[str] = set()
    partner = dictionary.partner(value)
    if partner and partner in headwords:
        related.add(partner)
    stem = _relation_stem(value, is_verb=is_verb)
    for headword, group in headwords.items():
        if headword == value:
            continue
        if dictionary.partner(headword) == value:
            related.add(headword)
            continue
        other = _relation_stem(headword, is_verb=group.tag == "v")
        if _common_prefix(stem, other) >= 4 and min(len(stem), len(other)) >= 4:
            related.add(headword)
    return tuple(sorted(related))


def _covered(
    value: str, related: tuple[str, ...], headwords: dict[str, HeadwordGroup]
) -> tuple[bool, int]:
    """Covered when the actual lemma appears in two distinct related examples."""
    for relation in related:
        headword = headwords[relation]
        count = sum(
            1
            for example in headword.examples
            if value in {lemma(token) for token in tokenize(example)}
        )
        if count >= 2:
            return True, count
    return False, 0


def analyze_mining(
    mining: DeckSnapshot,
    words: DeckSnapshot,
    *,
    dictionary: Dictionary | None = None,
    known_days: int = KNOWN_DAYS,
) -> MiningAnalysis:
    """Classify every content word in the mining deck against the word deck."""
    dictionary = dictionary or Dictionary()
    index = headword_index(words)
    evidence: dict[str, list[Evidence]] = {}
    classified: dict[str, str] = {}
    related_by_lemma: dict[str, tuple[str, ...]] = {}
    pos_by_lemma: dict[str, str] = {}
    total_tokens = 0
    skipped = {"function": 0, "pronoun": 0, "name": 0}

    for note in mining.notes:
        ru = clean_text(note.text("Front")).strip()
        en = clean_text(note.text("Back")).strip()
        tokens = tokenize(ru)
        total_tokens += len(tokens)
        readings: list[tuple[str, Reading]] = []
        seen: set[str] = set()
        for token in tokens:
            surface = normalize_token(token)
            reading = content_reading(token)
            if reading is None:
                continue
            if (
                reading.lemma in FUNCTION_LEMMAS
                or surface in FUNCTION_LEMMAS
                or reading.lemma in FUNCTION_ADVERBS
                or surface in FUNCTION_ADVERBS
            ):
                skipped["function"] += 1
                continue
            if reading.lemma in seen:
                continue
            seen.add(reading.lemma)
            pos_by_lemma.setdefault(reading.lemma, reading.pos)
            readings.append((token, reading))
        count = len(readings)
        for token, reading in readings:
            item = Evidence(
                mining_note_id=note.id,
                ru=ru,
                en=en,
                form=token,
                candidates=count,
                chars=len(ru),
                words=len(tokens),
            )
            evidence.setdefault(reading.lemma, []).append(item)

    exact_by_lemma: dict[str, tuple[HeadwordNote, ...]] = {}
    for value, items in evidence.items():
        matches = _matching_headwords(value, items, index, pos_by_lemma[value])
        if matches:
            exact_by_lemma[value] = matches
            classified[value] = "KNOWN" if _strongest(matches).known else "WEAK"
            continue
        related = related_headwords(
            value,
            index.by_lemma,
            dictionary,
            is_verb=pos_by_lemma.get(value) in {"VERB", "INFN", "PRTF", "GRND"},
        )
        related_by_lemma[value] = related
        covered, _ = _covered(value, related, index.by_lemma)
        classified[value] = "COVERED" if covered else "GAP"

    candidates: list[Candidate] = []
    for value, classification in classified.items():
        if classification not in {"WEAK", "GAP"}:
            continue
        items = sorted(evidence[value], key=lambda item: item.score)
        matches = exact_by_lemma.get(value)
        reading = _representative_reading(value, items, mining)
        target_note_id: int | None = None
        if matches:
            target = _target_note(matches)
            strongest = _strongest(matches)
            word = target.word
            tag = target.tag
            meaning = target.meaning
            note_ids = tuple(note.note_id for note in matches)
            interval = strongest.interval
            reps = strongest.reps
            lapses = strongest.lapses
            queue = strongest.queue
            existing = len(target.examples)
            free_slots = target.free_slots
            target_note_id = target.note_id
        else:
            entry = dictionary.lookup(value)
            word = entry.word if entry else value
            tag = entry_tag(dictionary, value, reading)
            meaning = entry.meaning if entry else ""
            if not meaning:
                meaning = _related_meaning(value, related_by_lemma.get(value, ()), index.by_lemma)
            note_ids = ()
            interval = reps = lapses = None
            queue = None
            existing = 0
            free_slots = 4
        best = items[0]
        candidates.append(
            Candidate(
                lemma=value,
                word=word,
                pos=reading.pos if reading else "NOUN",
                gender=reading.gender if reading else None,
                tag=tag,
                meaning=meaning,
                classification=classification,
                note_ids=note_ids,
                interval=interval,
                reps=reps or 0,
                lapses=lapses or 0,
                queue=queue,
                related=related_by_lemma.get(value, ()),
                evidence=tuple(items),
                best=best,
                needs_authored_first=not best.is_sentence,
                existing_examples=existing,
                free_slots=free_slots,
                target_note_id=target_note_id,
            )
        )

    candidates.sort(key=lambda item: (item.classification != "WEAK", -len(item.evidence), item.lemma))
    stats = _stats(evidence, classified, candidates, skipped, total_tokens)
    return MiningAnalysis(candidates=tuple(candidates), headwords=index, stats=stats)


def _representative_reading(value: str, items: list[Evidence], mining: DeckSnapshot) -> Reading | None:
    """The reading of ``value`` from its best evidence sentence."""
    if not items:
        return None
    note = mining.note_index.get(items[0].mining_note_id)
    if note is None:
        return None
    for token in tokenize(clean_text(note.text("Front"))):
        reading = content_reading(token)
        if reading and reading.lemma == value:
            return reading
    return None


def entry_tag(dictionary: Dictionary, value: str, reading: Reading | None) -> str:
    """The deck's short tag for a new headword."""
    entry = dictionary.lookup(value)
    pos = reading.pos if reading else (entry.pos if entry else "NOUN")
    gender = (reading.gender if reading else None) or (entry.gender if entry else None)
    return dictionary.tag(value, pos, gender)


def _related_meaning(
    value: str, related: tuple[str, ...], headwords: dict[str, HeadwordGroup]
) -> str:
    for relation in related:
        headword = headwords.get(relation)
        if headword and headword.meaning:
            return headword.meaning
    return ""


def _stats(
    evidence: dict[str, list[Evidence]],
    classified: dict[str, str],
    candidates: list[Candidate],
    skipped: dict[str, int],
    total_tokens: int,
) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for classification in classified.values():
        counts[classification] = counts.get(classification, 0) + 1
    by_pos: dict[str, int] = {}
    for candidate in candidates:
        by_pos[candidate.pos] = by_pos.get(candidate.pos, 0) + 1
    weak = [item for item in candidates if item.classification == "WEAK"]
    gap = [item for item in candidates if item.classification == "GAP"]
    return {
        "mining_tokens": total_tokens,
        "unique_content_lemmas": len(evidence),
        "known": counts.get("KNOWN", 0),
        "weak": counts.get("WEAK", 0),
        "covered": counts.get("COVERED", 0),
        "gap": counts.get("GAP", 0),
        "candidates": len(candidates),
        "by_classification": {
            "WEAK": len(weak),
            "GAP": len(gap),
        },
        "by_pos": dict(sorted(by_pos.items(), key=lambda item: (-item[1], item[0]))),
        "skipped_function_tokens": skipped["function"],
        "weak_with_free_slots": sum(1 for item in weak if item.free_slots > 0),
        "weak_already_full": sum(1 for item in weak if item.free_slots == 0),
        "gap_with_related": sum(1 for item in gap if item.related),
        "gap_without_related": sum(1 for item in gap if not item.related),
        "single_word_notes": sum(1 for item in candidates if item.needs_authored_first),
        "missing_meaning": sum(1 for item in candidates if not item.meaning),
        "missing_stress": sum(
            1 for item in candidates if "\u0301" not in item.word and "ё" not in item.word
        ),
    }
