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
from collections import Counter
from dataclasses import dataclass
from typing import Any, NamedTuple, TypedDict

from anki_deck_audit.dictionary import Dictionary
from anki_deck_audit.morphology import Morphology
from anki_deck_audit.pull import Pull


@dataclass(frozen=True)
class Mining:
    """The Sentence Mining analysis: is this word already covered?"""

    lang: str = "ru"

    KNOWN_DAYS = 200
    SLOT_COUNT = 4
    MAX_FREE_SLOTS = 3
    MIN_STEM_LENGTH = 3
    RELATED_STEM_LENGTH = 4
    CONTENT_POS = frozenset({"NOUN", "ADJF", "ADJS", "VERB", "INFN", "PRTF", "ADVB"})
    PRONOUN_POS = frozenset({"NPRO"})
    NAME_GRAMMEMES = frozenset({"Name", "Surn", "Patr", "Geox", "Orgn"})
    FUNCTION_GRAMMEMES = frozenset({"Apro", "Anum", "Abbr", "Fixd"})
    FUNCTION_LEMMAS = frozenset(
        {
            "это",
            "мой",
            "твой",
            "свой",
            "ваш",
            "наш",
            "его",
            "её",
            "их",
            "весь",
            "какой",
            "какой-то",
            "какой-нибудь",
            "каждый",
            "сам",
            "самый",
            "другой",
            "много",
            "надо",
            "можно",
            "нельзя",
            "нужно",
            "очень",
            "уже",
            "ещё",
            "здесь",
            "там",
            "теперь",
            "тогда",
            "всегда",
            "никогда",
            "часто",
            "только",
            "даже",
            "вот",
            "как",
            "так",
            "потому",
            "поэтому",
            "почему",
            "где",
            "куда",
            "когда",
            "откуда",
            "насколько",
            "пока",
            "назад",
            "есть",
            "быть",
            "был",
            "была",
            "было",
            "были",
            "который",
            "чей",
            "некоторый",
            "несколько",
            "столько",
            "сколько",
            "ничего",
            "никто",
            "всё",
            "все",
            "этот",
            "тот",
            "такой",
            "один",
            "одна",
            "одно",
            "два",
            "три",
            "четыре",
            "пять",
            "шесть",
            "семь",
            "восемь",
            "девять",
            "десять",
            "кто",
            "что",
            "чтобы",
            "если",
            "или",
            "но",
            "а",
            "и",
            "в",
            "во",
            "на",
            "с",
            "со",
            "к",
            "ко",
            "по",
            "о",
            "об",
            "от",
            "до",
            "из",
            "за",
            "под",
            "над",
            "при",
            "про",
            "для",
            "без",
            "через",
            "между",
            "около",
            "после",
            "перед",
            "вместо",
            "кроме",
            "также",
            "тоже",
            "ли",
            "же",
            "бы",
            "ведь",
            "мол",
            "де",
            "нет",
            "да",
            "ну",
            "ой",
            "ах",
            "ох",
            "увы",
            "ладно",
            "привет",
            "спасибо",
            "пожалуйста",
            "извините",
            "простите",
            "давай",
            "давайте",
            "сейчас",
            "тут",
            "иначе",
            "потом",
            "столь",
            "угодно",
        }
    )
    FUNCTION_ADVERBS = frozenset(
        {
            "очень",
            "уже",
            "ещё",
            "здесь",
            "там",
            "теперь",
            "тогда",
            "всегда",
            "никогда",
            "часто",
            "только",
            "даже",
            "вот",
            "как",
            "так",
            "потому",
            "поэтому",
            "почему",
            "где",
            "куда",
            "когда",
            "откуда",
            "насколько",
            "пока",
            "назад",
            "довольно",
            "почти",
            "вполне",
            "совсем",
            "вдруг",
            "опять",
            "снова",
            "вместе",
            "рядом",
            "далеко",
            "близко",
            "высоко",
            "низко",
            "хорошо",
            "плохо",
            "быстро",
            "медленно",
            "громко",
            "тихо",
            "легко",
            "трудно",
            "весело",
            "грустно",
            "холодно",
            "жарко",
            "темно",
            "светло",
            "ясно",
            "понятно",
            "непонятно",
            "приятно",
            "удивительно",
            "страшно",
            "смешно",
            "интересно",
            "важно",
            "нужно",
            "можно",
            "нельзя",
            "достаточно",
            "наверное",
            "наверняка",
            "вероятно",
            "возможно",
            "конечно",
            "разумеется",
            "кстати",
            "похоже",
            "просто",
            "обычно",
            "ежедневно",
            "давным-давно",
            "взамен",
            "всерьёз",
            "наизусть",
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
            return self.interval is not None and self.interval >= Mining.KNOWN_DAYS

        @property
        def free_slots(self) -> int:
            return min(Mining.MAX_FREE_SLOTS, max(0, Mining.SLOT_COUNT - len(self.examples)))

    @dataclass(frozen=True)
    class HeadwordGroup:
        """Every note for one lemma — used for related-example coverage."""

        lemma: str
        notes: tuple[Mining.HeadwordNote, ...]
        examples: tuple[str, ...]
        example_lemmas: frozenset[str]

        @property
        def best(self) -> Mining.HeadwordNote:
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

    class HeadwordGroups(dict[str, "Mining.HeadwordGroup"]):
        """Lemma -> its headword group."""

    class EvidenceMap(dict[str, list["Mining.Evidence"]]):
        """Lemma -> its evidence sentences."""

    class TokenReading(NamedTuple):
        token: str
        reading: Mining.Reading

    class TokenReadings(list["Mining.TokenReading"]):
        """The content-token readings in one sentence."""

    class Covered(NamedTuple):
        covered: bool
        count: int

    class FormsIndex(dict[str, tuple["Mining.HeadwordNote", ...]]):
        """Surface form -> the notes that spell it."""

    @dataclass(frozen=True)
    class HeadwordIndex:
        """The vocabulary deck indexed both by lemma and by surface form."""

        notes: tuple[Mining.HeadwordNote, ...]
        by_form: Mining.FormsIndex
        by_lemma: Mining.HeadwordGroups

    class EvidenceScore(NamedTuple):
        """Sort key for one evidence sentence; lower is better."""

        sentence: int
        candidates: int
        chars: int
        note_id: int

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
        def score(self) -> Mining.EvidenceScore:
            """Lower is better: a real sentence, then fewest other unknowns."""
            return Mining.EvidenceScore(
                sentence=0 if self.is_sentence else 1,
                candidates=self.candidates,
                chars=self.chars,
                note_id=self.mining_note_id,
            )

    class CardPayload(TypedDict):
        interval: int | None
        reps: int
        lapses: int
        queue: int | None

    class EvidencePayload(TypedDict):
        mining_note_id: int
        ru: str
        en: str
        form: str
        candidates: int
        chars: int
        words: int

    class CandidatePayload(TypedDict):
        lemma: str
        word: str
        pos: str
        gender: str | None
        tag: str
        meaning: str
        classification: str
        note_ids: list[int]
        target_note_id: int | None
        card: Any
        related: list[str]
        needs_authored_first: bool
        existing_examples: int
        free_slots: int
        best: Any
        evidence: list[Any]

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
        evidence: tuple[Mining.Evidence, ...]
        best: Mining.Evidence
        needs_authored_first: bool
        existing_examples: int = 0
        free_slots: int = 4
        target_note_id: int | None = None

        @classmethod
        def from_payload(cls, payload: Mining.CandidatePayload) -> Mining.Candidate:
            def evidence(item: Mining.EvidencePayload) -> Mining.Evidence:
                return Mining.Evidence(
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
                free_slots=int(payload.get("free_slots", Mining.SLOT_COUNT)),
                target_note_id=int(target) if target is not None else None,
            )

        def to_payload(self) -> Mining.CandidatePayload:
            return Mining.CandidatePayload(
                lemma=self.lemma,
                word=self.word,
                pos=self.pos,
                gender=self.gender,
                tag=self.tag,
                meaning=self.meaning,
                classification=self.classification,
                note_ids=list(self.note_ids),
                target_note_id=self.target_note_id,
                card=Mining.CardPayload(
                    interval=self.interval,
                    reps=self.reps,
                    lapses=self.lapses,
                    queue=self.queue,
                ),
                related=list(self.related),
                needs_authored_first=self.needs_authored_first,
                existing_examples=self.existing_examples,
                free_slots=self.free_slots,
                best=Mining.EvidencePayload(
                    mining_note_id=self.best.mining_note_id,
                    ru=self.best.ru,
                    en=self.best.en,
                    form=self.best.form,
                    candidates=self.best.candidates,
                    chars=self.best.chars,
                    words=self.best.words,
                ),
                evidence=[
                    Mining.EvidencePayload(
                        mining_note_id=item.mining_note_id,
                        ru=item.ru,
                        en=item.en,
                        form=item.form,
                        candidates=item.candidates,
                        chars=item.chars,
                        words=item.words,
                    )
                    for item in self.evidence
                ],
            )

    class ClassificationCounts(TypedDict):
        WEAK: int
        GAP: int

    class Stats(TypedDict):
        mining_tokens: int
        unique_content_lemmas: int
        known: int
        weak: int
        covered: int
        gap: int
        candidates: int
        by_classification: Any
        by_pos: dict[str, int]
        skipped_function_tokens: int
        weak_with_free_slots: int
        weak_already_full: int
        gap_with_related: int
        gap_without_related: int
        single_word_notes: int
        missing_meaning: int
        missing_stress: int

    class SourcePayload(TypedDict):
        mining_deck: str
        words_deck: str
        known_days: int
        dictionary: str

    class AnalysisPayload(TypedDict):
        source: Any
        stats: Any
        candidates: list[Any]

    @dataclass(frozen=True)
    class MiningAnalysis:
        candidates: tuple[Mining.Candidate, ...]
        headwords: Mining.HeadwordIndex
        stats: Any

        def payload(self, *, source: Any) -> Any:
            return Mining.AnalysisPayload(
                source=source,
                stats=self.stats,
                candidates=[candidate.to_payload() for candidate in self.candidates],
            )

    @staticmethod
    def normalize_token(token: str) -> str:
        """Repair Latin lookalikes and drop stress marks before parsing."""
        return Mining._ACUTE_RE.sub("", token).translate(Mining._LOOKALIKES).lower()

    @staticmethod
    def tokenize(text: str) -> list[str]:
        """Cyrillic tokens in written order, original case preserved."""
        return Mining._TOKEN_RE.findall(Mining._ACUTE_RE.sub("", text.translate(Mining._LOOKALIKES)))

    @staticmethod
    def _reading(parse: Any) -> Mining.Reading:
        tag = parse.tag
        return Mining.Reading(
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

    @staticmethod
    def contains_lemma(text: str, lemma: str) -> bool:
        """Does any token in ``text`` read as ``lemma``?"""
        return any(
            (reading := Mining.content_reading(token)) is not None and reading.lemma == lemma
            for token in Mining.tokenize(text)
        )

    @staticmethod
    def content_reading(token: str) -> Mining.Reading | None:
        """The content-word reading of one token, or ``None`` for function words.

        Pymorphy tags demonstratives (``этот``, ``весь``, ``такой``) as
        adjectives and a lowercase surname (``волков``) as a proper noun.  The
        first reading wins; a content reading only overrides it on a score tie
        (``правда`` is PRCL and NOUN at the same score), and a lowercase
        name-looking token falls back to its common-noun reading.
        """
        parses = Morphology.analyzer().parse(Dictionary.strip_marks(Mining.normalize_token(token)))
        if not parses:
            return None
        best = Mining._reading(parses[0])
        capitalized = token[:1].isupper()

        def function(reading: Mining.Reading) -> bool:
            if reading.pos not in Mining.CONTENT_POS:
                return True
            if reading.pos in Mining.PRONOUN_POS or reading.grammemes & Mining.FUNCTION_GRAMMEMES:
                return True
            return bool(reading.grammemes & Mining.NAME_GRAMMEMES)

        if not function(best):
            return best
        if best.grammemes & Mining.NAME_GRAMMEMES and not capitalized:
            for parse in parses[1:]:
                reading = Mining._reading(parse)
                if reading.pos in Mining.CONTENT_POS and not function(reading):
                    return reading
        # A function reading that ties with a content reading is ambiguous
        # (правда: particle vs noun).  Prefer the content reading.
        tied = [
            Mining._reading(parse)
            for parse in parses
            if parse.score >= best.score - Mining._EPSILON
            and Mining._reading(parse).pos in Mining.CONTENT_POS
            and not function(Mining._reading(parse))
        ]
        if tied:
            return tied[0]
        return None

    FUNCTION_TAGS = frozenset({"adv", "part", "prep", "conj", "interj", "num", "pron"})

    @staticmethod
    def headword_lemma(word_field: str, tag: str) -> str:
        """The lemma of a ``Morphology.Word`` field, using the deck tag to pick the lexeme.

        ``влюблённый`` tagged ``a`` must resolve to the adjective, not the verb
        ``влюбить``; a function-tagged word is its own lemma.
        """
        tag = tag.strip()
        for part in re.split(r"[,;/]", word_field):
            for token in Mining.tokenize(part):
                if tag in Mining.FUNCTION_TAGS:
                    return Mining.normalize_token(token)
                parse = Mining._best_parse_for_tag(token, tag)
                if parse is not None:
                    return parse.normal_form
        return ""

    @staticmethod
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

    @staticmethod
    def _best_parse_for_tag(word: str, tag: str) -> Any | None:
        """Prefer the parse whose POS the note's tag describes.

        ``дорого́й`` tagged ``a`` must parse as the adjective, not as a form of
        the noun ``дорога``; ``мо́жет`` tagged ``adv`` is the adverb, not the verb
        ``мочь``.
        """
        parses = Morphology.analyzer().parse(Dictionary.strip_marks(word))
        preferred = Mining._tag_positions(tag)
        for parse in parses:
            if str(parse.tag.POS) in preferred:
                return parse
        return parses[0] if parses else None

    class NoteForms(NamedTuple):
        """Surface forms, lemma and display surface of one vocabulary note."""

        forms: frozenset[str]
        lemma: str
        surface: str

    @staticmethod
    def _note_forms(word_field: str, tag: str) -> Mining.NoteForms:
        """Surface forms, the lemma, and the display surface of one note."""
        forms: set[str] = set()
        value = ""
        surfaces: list[str] = []
        for part in re.split(r"[,;/]", word_field):
            for token in Mining.tokenize(part):
                surface = Mining.normalize_token(token)
                if not surface:
                    continue
                surfaces.append(surface)
                forms.add(surface)
                parse = Mining._best_parse_for_tag(surface, tag)
                if parse is None:
                    value = value or surface
                    continue
                value = value or parse.normal_form
                if tag.strip() in {"nm", "nf", "nn", "nc", "n-", "n", "v", "a", "a, n-"}:
                    forms.update(Mining.normalize_token(form.word) for form in parse.lexeme)
        return Mining.NoteForms(forms=frozenset(forms), lemma=value, surface=" ".join(surfaces))

    class CardState(NamedTuple):
        """The scheduling state of the note's strongest word card."""

        interval: int | None
        reps: int
        lapses: int
        queue: int | None

    @staticmethod
    def _card_state(snapshot: Pull.DeckSnapshot, note_id: int) -> Mining.CardState:
        cards = [card for card in snapshot.cards_for_note(note_id) if card.ord in (0, 1)]
        if not cards:
            return Mining.CardState(interval=None, reps=0, lapses=0, queue=None)
        card = max(cards, key=lambda item: item.interval)
        return Mining.CardState(interval=card.interval, reps=card.reps, lapses=card.lapses, queue=card.queue)

    @staticmethod
    def headword_index(snapshot: Pull.DeckSnapshot) -> Mining.HeadwordIndex:
        """Index every vocabulary note by its own word forms and by lemma.

        Duplicate notes for one lemma are kept separate: a known ``мочь`` note
        must not be hidden by an adverb ``мо́жет`` note that happens to share the
        lemma.  The lemma groups exist only for the related-example coverage rule.
        """
        notes: list[Mining.HeadwordNote] = []
        by_form: dict[str, list[Mining.HeadwordNote]] = {}
        grouped: dict[str, list[Mining.HeadwordNote]] = {}
        for note in snapshot.notes:
            word_field = note.text("Word")
            tag = note.text("Tag")
            forms, value, surface = Mining._note_forms(word_field, tag)
            if not forms or not value:
                continue
            note_examples = tuple(
                Morphology.clean_text(note.text(field)).strip()
                for field in Mining.SENTENCE_EXAMPLES
                if Morphology.clean_text(note.text(field)).strip()
            )
            interval, reps, lapses, queue = Mining._card_state(snapshot, note.id)
            headword = Mining.HeadwordNote(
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

        by_lemma: dict[str, Mining.HeadwordGroup] = {}
        for value, group_notes in grouped.items():
            group_examples: list[str] = []
            example_lemmas: set[str] = set()
            for headword in group_notes:
                group_examples.extend(headword.examples)
                for example in headword.examples:
                    example_lemmas.update(Morphology.lemma(token) for token in Mining.tokenize(example))
            by_lemma[value] = Mining.HeadwordGroup(
                lemma=value,
                notes=tuple(group_notes),
                examples=tuple(group_examples),
                example_lemmas=frozenset(example_lemmas),
            )
        return Mining.HeadwordIndex(
            notes=tuple(notes),
            by_form=Mining.FormsIndex({form: tuple(items) for form, items in by_form.items()}),
            by_lemma=Mining.HeadwordGroups(by_lemma),
        )

    @staticmethod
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

    @staticmethod
    def _matching_headwords(
        value: str, items: list[Mining.Evidence], index: Mining.HeadwordIndex, pos: str
    ) -> tuple[Mining.HeadwordNote, ...]:
        """Notes that actually own a form found in the mined sentence.

        The tag filter keeps the verb ``мочь`` apart from the adverb ``мо́жет``
        and the noun ``доро́га`` apart from the short adjective ``дорого́й``.  A
        lemma match wins over a mere form match when both exist, so a genitive
        ``вина`` resolves to ``вина́`` (fault), not ``вино́`` (wine).
        """
        forms = {Mining.normalize_token(item.form) for item in items}
        forms.add(value)
        found: dict[int, Mining.HeadwordNote] = {
            note.note_id: note
            for form in forms
            for note in index.by_form.get(form, ())
            # A function-tagged note still covers a word it spells exactly
            # (пра́вда tagged part, but the noun is the same string).  A
            # different surface (дава́й vs давать) does not.
            if Mining._tag_matches(note.tag, pos) or (note.surface == value and note.lemma == value)
        }
        matches = list(found.values())
        preferred = [note for note in matches if note.lemma == value]
        return tuple(preferred or matches)

    @staticmethod
    def _strongest(matches: tuple[Mining.HeadwordNote, ...]) -> Mining.HeadwordNote:
        return max(matches, key=lambda note: (note.interval or -1, note.reps))

    @staticmethod
    def _target_note(matches: tuple[Mining.HeadwordNote, ...]) -> Mining.HeadwordNote:
        """The note to amend: a free-slot note first, then the weakest one."""
        with_slots = [note for note in matches if note.free_slots > 0]
        pool = with_slots or list(matches)
        return min(pool, key=lambda note: (note.interval or 0, -note.free_slots, note.note_id))

    @staticmethod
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
        "недо",
        "пере",
        "при",
        "про",
        "пре",
        "вы",
        "за",
        "на",
        "от",
        "до",
        "раз",
        "рас",
        "из",
        "ис",
        "под",
        "над",
        "об",
        "обо",
        "воз",
        "вос",
        "низ",
        "нис",
        "пред",
        "без",
        "бес",
        "вз",
        "вс",
        "по",
        "со",
        "у",
        "с",
        "в",
        "о",
    )

    @staticmethod
    def _relation_stem(value: str, *, is_verb: bool) -> str:
        if not is_verb:
            return value
        for prefix in Mining._VERB_PREFIXES:
            if value.startswith(prefix) and len(value) - len(prefix) >= Mining.MIN_STEM_LENGTH:
                return value[len(prefix) :]
        return value

    @staticmethod
    def related_headwords(
        value: str,
        headwords: Mining.HeadwordGroups,
        dictionary: Dictionary,
        *,
        is_verb: bool = False,
    ) -> tuple[str, ...]:
        """Headwords that share the word's root: aspect partner or same stem."""
        related: set[str] = set()
        partner = dictionary.partner(value)
        if partner and partner in headwords:
            related.add(partner)
        stem = Mining._relation_stem(value, is_verb=is_verb)
        for headword, group in headwords.items():
            if headword == value:
                continue
            if dictionary.partner(headword) == value:
                related.add(headword)
                continue
            other = Mining._relation_stem(headword, is_verb=group.tag == "v")
            if (
                Mining._common_prefix(stem, other) >= Mining.RELATED_STEM_LENGTH
                and min(len(stem), len(other)) >= Mining.RELATED_STEM_LENGTH
            ):
                related.add(headword)
        return tuple(sorted(related))

    @staticmethod
    def _covered(value: str, related: tuple[str, ...], headwords: Mining.HeadwordGroups) -> Mining.Covered:
        """Covered when the actual lemma appears in two distinct related examples."""
        for relation in related:
            headword = headwords[relation]
            count = sum(
                1
                for example in headword.examples
                if value in {Morphology.lemma(token) for token in Mining.tokenize(example)}
            )
            if count >= 2:
                return Mining.Covered(covered=True, count=count)
        return Mining.Covered(covered=False, count=0)

    @staticmethod
    def _is_function_word(reading: Mining.Reading, surface: str) -> bool:
        """A pronoun/determiner/function word is not vocabulary."""
        return (
            reading.lemma in Mining.FUNCTION_LEMMAS
            or surface in Mining.FUNCTION_LEMMAS
            or reading.lemma in Mining.FUNCTION_ADVERBS
            or surface in Mining.FUNCTION_ADVERBS
        )

    @staticmethod
    def _note_readings(tokens: list[str], skipped: Counter[str]) -> Mining.TokenReadings:
        """One reading per content lemma in a mined sentence, in first-seen order."""
        readings = Mining.TokenReadings()
        seen: set[str] = set()
        for token in tokens:
            surface = Mining.normalize_token(token)
            reading = Mining.content_reading(token)
            if reading is None:
                continue
            if Mining._is_function_word(reading, surface):
                skipped["function"] += 1
                continue
            if reading.lemma in seen:
                continue
            seen.add(reading.lemma)
            readings.append(Mining.TokenReading(token=token, reading=reading))
        return readings

    class EvidenceRows(NamedTuple):
        """The evidence, lemma POS, token count and skipped-token tally."""

        evidence: dict[str, list[Mining.Evidence]]
        pos_by_lemma: dict[str, str]
        total_tokens: int
        skipped: Counter[str]

    @staticmethod
    def _collect_evidence(mining: Pull.DeckSnapshot) -> Mining.EvidenceRows:
        evidence: dict[str, list[Mining.Evidence]] = {}
        pos_by_lemma: dict[str, str] = {}
        total_tokens = 0
        skipped: Counter[str] = Counter()
        for note in mining.notes:
            ru = Morphology.clean_text(note.text("Front")).strip()
            en = Morphology.clean_text(note.text("Back")).strip()
            tokens = Mining.tokenize(ru)
            total_tokens += len(tokens)
            readings = Mining._note_readings(tokens, skipped)
            for token, reading in readings:
                pos_by_lemma.setdefault(reading.lemma, reading.pos)
                evidence.setdefault(reading.lemma, []).append(
                    Mining.Evidence(
                        mining_note_id=note.id,
                        ru=ru,
                        en=en,
                        form=token,
                        candidates=len(readings),
                        chars=len(ru),
                        words=len(tokens),
                    )
                )
        return Mining.EvidenceRows(
            evidence=evidence, pos_by_lemma=pos_by_lemma, total_tokens=total_tokens, skipped=skipped
        )

    class Classification(NamedTuple):
        """Mining.Classification plus the exact-headword and related-lemma maps."""

        classified: dict[str, str]
        exact_by_lemma: dict[str, tuple[Mining.HeadwordNote, ...]]
        related_by_lemma: dict[str, tuple[str, ...]]

    @staticmethod
    def _classify(
        evidence: Mining.EvidenceMap,
        index: Mining.HeadwordIndex,
        dictionary: Dictionary,
        pos_by_lemma: dict[str, str],
    ) -> Mining.Classification:
        exact_by_lemma: dict[str, tuple[Mining.HeadwordNote, ...]] = {}
        classified: dict[str, str] = {}
        related_by_lemma: dict[str, tuple[str, ...]] = {}
        for value, items in evidence.items():
            matches = Mining._matching_headwords(value, items, index, pos_by_lemma[value])
            if matches:
                exact_by_lemma[value] = matches
                classified[value] = "KNOWN" if Mining._strongest(matches).known else "WEAK"
                continue
            related = Mining.related_headwords(
                value,
                index.by_lemma,
                dictionary,
                is_verb=pos_by_lemma.get(value) in {"VERB", "INFN", "PRTF", "GRND"},
            )
            related_by_lemma[value] = related
            covered, _ = Mining._covered(value, related, index.by_lemma)
            classified[value] = "COVERED" if covered else "GAP"
        return Mining.Classification(
            classified=classified, exact_by_lemma=exact_by_lemma, related_by_lemma=related_by_lemma
        )

    @dataclass(frozen=True)
    class CandidateContext:
        """The classified evidence, dictionary and index one candidate reads."""

        evidence: dict[str, list[Mining.Evidence]]
        exact_by_lemma: dict[str, tuple[Mining.HeadwordNote, ...]]
        related_by_lemma: dict[str, tuple[str, ...]]
        dictionary: Dictionary
        index: Mining.HeadwordIndex
        mining: Pull.DeckSnapshot
        pos_by_lemma: dict[str, str]

    class CandidateState(NamedTuple):
        word: str
        tag: str
        meaning: str
        note_ids: tuple[int, ...]
        interval: int | None
        reps: int
        lapses: int
        queue: int | None
        existing: int
        free_slots: int
        target_note_id: int | None

    @staticmethod
    def _matched_state(matches: tuple[Mining.HeadwordNote, ...]) -> Mining.CandidateState:
        target = Mining._target_note(matches)
        strongest = Mining._strongest(matches)
        return Mining.CandidateState(
            word=target.word,
            tag=target.tag,
            meaning=target.meaning,
            note_ids=tuple(note.note_id for note in matches),
            interval=strongest.interval,
            reps=strongest.reps,
            lapses=strongest.lapses,
            queue=strongest.queue,
            existing=len(target.examples),
            free_slots=target.free_slots,
            target_note_id=target.note_id,
        )

    @staticmethod
    def _gap_state(
        value: str, reading: Mining.Reading | None, context: Mining.CandidateContext
    ) -> Mining.CandidateState:
        entry = context.dictionary.lookup(value)
        meaning = entry.meaning if entry else ""
        if not meaning:
            meaning = Mining._related_meaning(value, context.related_by_lemma.get(value, ()), context.index.by_lemma)
        return Mining.CandidateState(
            word=entry.word if entry else value,
            tag=Mining.entry_tag(context.dictionary, value, reading),
            meaning=meaning,
            note_ids=(),
            interval=None,
            reps=0,
            lapses=0,
            queue=None,
            existing=0,
            free_slots=Mining.SLOT_COUNT,
            target_note_id=None,
        )

    @staticmethod
    def _candidate_for(value: str, classification: str, context: Mining.CandidateContext) -> Mining.Candidate:
        items = sorted(context.evidence[value], key=lambda item: item.score)
        matches = context.exact_by_lemma.get(value)
        reading = Mining._representative_reading(value, items, context.mining)
        state = Mining._matched_state(matches) if matches else Mining._gap_state(value, reading, context)
        best = items[0]
        return Mining.Candidate(
            lemma=value,
            word=state.word,
            pos=reading.pos if reading else "NOUN",
            gender=reading.gender if reading else None,
            tag=state.tag,
            meaning=state.meaning,
            classification=classification,
            note_ids=state.note_ids,
            interval=state.interval,
            reps=state.reps or 0,
            lapses=state.lapses or 0,
            queue=state.queue,
            related=context.related_by_lemma.get(value, ()),
            evidence=tuple(items),
            best=best,
            needs_authored_first=not best.is_sentence,
            existing_examples=state.existing,
            free_slots=state.free_slots,
            target_note_id=state.target_note_id,
        )

    @staticmethod
    def analyze_mining(
        mining: Pull.DeckSnapshot,
        words: Pull.DeckSnapshot,
        *,
        dictionary: Dictionary | None = None,
        known_days: int | None = None,
    ) -> Mining.MiningAnalysis:
        """Classify every content word in the mining deck against the word deck."""
        known_days = Mining.KNOWN_DAYS if known_days is None else known_days
        dictionary = dictionary or Dictionary.empty()
        index = Mining.headword_index(words)
        rows = Mining._collect_evidence(mining)
        classification = Mining._classify(Mining.EvidenceMap(rows.evidence), index, dictionary, rows.pos_by_lemma)
        evidence = Mining.EvidenceMap(rows.evidence)
        classified = classification.classified
        exact_by_lemma = classification.exact_by_lemma
        related_by_lemma = classification.related_by_lemma
        pos_by_lemma = rows.pos_by_lemma
        context = Mining.CandidateContext(
            evidence=evidence,
            exact_by_lemma=exact_by_lemma,
            related_by_lemma=related_by_lemma,
            dictionary=dictionary,
            index=index,
            mining=mining,
            pos_by_lemma=pos_by_lemma,
        )
        candidates = [
            Mining._candidate_for(value, classification, context)
            for value, classification in classified.items()
            if classification in {"WEAK", "GAP"}
        ]
        candidates.sort(key=lambda item: (item.classification != "WEAK", -len(item.evidence), item.lemma))
        stats = Mining._stats(evidence, classified, candidates, rows.skipped, rows.total_tokens)
        return Mining.MiningAnalysis(candidates=tuple(candidates), headwords=index, stats=stats)

    @staticmethod
    def _representative_reading(
        value: str, items: list[Mining.Evidence], mining: Pull.DeckSnapshot
    ) -> Mining.Reading | None:
        """The reading of ``value`` from its best evidence sentence."""
        if not items:
            return None
        note = mining.note_index.get(items[0].mining_note_id)
        if note is None:
            return None
        for token in Mining.tokenize(Morphology.clean_text(note.text("Front"))):
            reading = Mining.content_reading(token)
            if reading and reading.lemma == value:
                return reading
        return None

    @staticmethod
    def entry_tag(dictionary: Dictionary, value: str, reading: Mining.Reading | None) -> str:
        """The deck's short tag for a new headword."""
        entry = dictionary.lookup(value)
        pos = reading.pos if reading else (entry.pos if entry else "NOUN")
        gender = (reading.gender if reading else None) or (entry.gender if entry else None)
        return dictionary.tag(value, pos, gender)

    @staticmethod
    def _related_meaning(value: str, related: tuple[str, ...], headwords: Mining.HeadwordGroups) -> str:
        for relation in related:
            headword = headwords.get(relation)
            if headword and headword.meaning:
                return headword.meaning
        return ""

    @staticmethod
    def _count(items: list[Mining.Candidate], predicate: Any) -> int:
        """How many candidates satisfy a named predicate."""
        return sum(1 for item in items if predicate(item))

    @staticmethod
    def _stats(
        evidence: Mining.EvidenceMap,
        classified: dict[str, str],
        candidates: list[Mining.Candidate],
        skipped: dict[str, int],
        total_tokens: int,
    ) -> Mining.Stats:
        counts = dict(Counter(classified.values()))
        by_pos = dict(Counter(candidate.pos for candidate in candidates))
        weak = [item for item in candidates if item.classification == "WEAK"]
        gap = [item for item in candidates if item.classification == "GAP"]
        return Mining.Stats(
            mining_tokens=total_tokens,
            unique_content_lemmas=len(evidence),
            known=counts.get("KNOWN", 0),
            weak=counts.get("WEAK", 0),
            covered=counts.get("COVERED", 0),
            gap=counts.get("GAP", 0),
            candidates=len(candidates),
            by_classification=Mining.ClassificationCounts(WEAK=len(weak), GAP=len(gap)),
            by_pos=dict(sorted(by_pos.items(), key=lambda item: (-item[1], item[0]))),
            skipped_function_tokens=skipped["function"],
            weak_with_free_slots=Mining._count(weak, lambda item: item.free_slots > 0),
            weak_already_full=Mining._count(weak, lambda item: item.free_slots == 0),
            gap_with_related=Mining._count(gap, lambda item: bool(item.related)),
            gap_without_related=Mining._count(gap, lambda item: not item.related),
            single_word_notes=Mining._count(candidates, lambda item: item.needs_authored_first),
            missing_meaning=Mining._count(candidates, lambda item: not item.meaning),
            missing_stress=Mining._count(
                candidates,
                lambda item: "\u0301" not in item.word and "ё" not in item.word,
            ),
        )
