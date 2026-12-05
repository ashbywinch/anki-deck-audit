"""Author contrast sentences for Sentence Mining candidates.

The mined sentence supplies the anchor example for a new note; this module
supplies the 2–3 short, form-contrasting sentences around it.  Forms come
from the OpenRussian dictionary when it has the word and from pymorphy3's
paradigm when it does not.  Every proposed set is run through the same
quality gate as the 514-word remedy (:mod:`anki_deck_audit.sentences`); a
set that cannot pass is reported, never written.

Pure module: no Anki, no network.  Applying the authored sets is
:mod:`anki_deck_audit.mining_apply`.
"""

from __future__ import annotations

import itertools
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from anki_deck_audit.dictionary import Dictionary, strip_marks
from anki_deck_audit.mining import Candidate, contains_lemma
from anki_deck_audit.morph import analyzer
from anki_deck_audit.sentences import (
    MAX_CHARS,
    MAX_WORDS,
    Sentence,
    SentenceSet,
    free_slots,
    validate,
)

SLOT_NAMES = ("First", "Second", "Third", "Fourth")


@dataclass(frozen=True)
class FormSheet:
    """The forms one candidate's templates may use, keyed by role."""

    word: str
    pos: str
    gender: str | None
    forms: dict[str, str]
    branch: str
    invariant: bool
    predicative: bool
    plural_only: bool
    transitive: bool

    def get(self, name: str) -> str:
        return self.forms.get(name, "")


@dataclass(frozen=True)
class Draft:
    ru: str
    en: str


@dataclass(frozen=True)
class MiningSet:
    """One authored vocabulary note: a mined first example plus contrasts."""

    lemma: str
    word: str
    tag: str
    meaning: str
    classification: str
    note_id: int | None
    first_ru: str
    first_en: str
    sentences: tuple[Sentence, ...]
    pos: str = ""
    invariant: bool = False
    trusted: bool = False

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> MiningSet:
        return cls(
            lemma=str(payload["lemma"]),
            word=str(payload["word"]),
            tag=str(payload["tag"]),
            meaning=str(payload["meaning"]),
            classification=str(payload["classification"]),
            note_id=int(payload["note_id"]) if payload.get("note_id") is not None else None,
            first_ru=str(payload.get("first_ru", "")),
            first_en=str(payload.get("first_en", "")),
            sentences=tuple(Sentence.from_mapping(item) for item in payload.get("sentences", [])),
            pos=str(payload.get("pos", "")),
            invariant=bool(payload.get("invariant", False)),
            trusted=bool(payload.get("trusted", False)),
        )

    def to_payload(self) -> dict[str, Any]:
        return {
            "lemma": self.lemma,
            "word": self.word,
            "tag": self.tag,
            "meaning": self.meaning,
            "classification": self.classification,
            "note_id": self.note_id,
            "first_ru": self.first_ru,
            "first_en": self.first_en,
            "pos": self.pos,
            "invariant": self.invariant,
            "trusted": self.trusted,
            "sentences": [{"slot": sentence.slot, "ru": sentence.ru, "en": sentence.en} for sentence in self.sentences],
        }


@dataclass(frozen=True)
class AuthorResult:
    sets: tuple[MiningSet, ...]
    findings: tuple[str, ...]
    skipped_full: tuple[str, ...]
    skipped_nonword: tuple[str, ...]
    stats: dict[str, int]


def load_candidates(path: Path) -> list[Candidate]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return [Candidate.from_payload(item) for item in payload["candidates"]]


def _clean_form(value: str) -> str:
    """The dictionary sometimes lists variants comma-separated; keep one."""
    return strip_marks(value).split(",")[0].strip()


def _dictionary_forms(entry: Any) -> dict[str, str]:
    """Map the OpenRussian column names onto the template roles."""
    mapping = {
        "sg_nom": "nom",
        "sg_gen": "gen",
        "sg_dat": "dat",
        "sg_acc": "acc",
        "sg_inst": "inst",
        "sg_prep": "prep",
        "pl_nom": "pl_nom",
        "pl_gen": "pl_gen",
        "pl_dat": "pl_dat",
        "pl_acc": "pl_acc",
        "pl_inst": "pl_inst",
        "pl_prep": "pl_prep",
        "past_m": "past_m",
        "past_f": "past_f",
        "past_n": "past_n",
        "past_pl": "past_pl",
        "presfut_sg1": "pres1",
        "presfut_sg2": "pres2",
        "presfut_sg3": "pres3",
        "presfut_pl1": "pres1_pl",
        "imperative_sg": "imp_sg",
        "imperative_pl": "imp_pl",
        "decl_m_nom": "adj_m",
        "decl_f_nom": "adj_f",
        "decl_n_nom": "adj_n",
        "decl_pl_nom": "adj_pl",
        "short_m": "short_m",
        "short_f": "short_f",
        "short_n": "short_n",
        "short_pl": "short_pl",
    }
    forms: dict[str, str] = {}
    for column, role in mapping.items():
        value = entry.form(column)
        if value:
            forms[role] = _clean_form(value)
    return forms


_SHORT_GENDER = {"masc": "m", "femn": "f", "neut": "n"}
_POS_FAMILY = {
    "NOUN": {"NOUN"},
    "VERB": {"INFN", "VERB"},
    "INFN": {"INFN", "VERB"},
    "ADJF": {"ADJF", "ADJS"},
    "ADJS": {"ADJF", "ADJS"},
    "PRTF": {"PRTF"},
}


def _set_numbered(forms: dict[str, str], prefix: str, tag: Any, text: str, gender: str) -> None:
    """Store a form under ``<prefix>pl`` or ``<prefix><gender>``."""
    if tag.number == "plur":
        forms.setdefault(f"{prefix}pl", text)
    elif gender:
        forms.setdefault(f"{prefix}{gender}", text)


def _noun_form(forms: dict[str, str], tag: Any, text: str) -> None:
    if tag.number == "plur":
        forms.setdefault(f"pl_{tag.case or 'nomn'}", text)
    elif tag.case:
        forms.setdefault(tag.case, text)


def _verb_form(forms: dict[str, str], tag: Any, text: str, gender: str) -> None:
    if tag.tense == "past":
        _set_numbered(forms, "past_", tag, text, gender)
    elif tag.person:
        person = str(tag.person).replace("per", "")
        suffix = "_pl" if tag.number == "plur" else ""
        forms.setdefault(f"pres{person}{suffix}", text)


def _adj_form(forms: dict[str, str], form_pos: str, tag: Any, text: str, gender: str) -> None:
    if form_pos == "ADJS":
        _set_numbered(forms, "short_", tag, text, gender)
    elif tag.case == "nomn":
        _set_numbered(forms, "adj_", tag, text, gender)


def _form_for_pos(forms: dict[str, str], form_pos: str, tag: Any, text: str, gender: str) -> None:
    # lucidlint: ignore conditional-polymorphism the four arms are the closed pymorphy POS grammar
    if form_pos == "NOUN":
        _noun_form(forms, tag, text)
    elif form_pos in {"VERB", "INFN"}:
        _verb_form(forms, tag, text, gender)
    elif form_pos in {"ADJF", "ADJS"}:
        _adj_form(forms, form_pos, tag, text, gender)
    elif form_pos == "PRTF":
        _set_numbered(forms, "part_", tag, text, gender)


def _pymorphy_forms(word: str, pos: str) -> dict[str, str]:
    forms: dict[str, str] = {}
    parses = analyzer().parse(strip_marks(word))
    if not parses:
        return forms
    preferred = _POS_FAMILY.get(pos, set())
    parsed = next((item for item in parses if str(item.tag.POS) in preferred), parses[0])
    for form in parsed.lexeme:
        tag = form.tag
        if tag.POS is None or not form.word:
            continue
        text = _clean_form(form.word)
        gender = _SHORT_GENDER.get(tag.gender or "", "")
        _form_for_pos(forms, str(tag.POS), tag, text, gender)
    return forms


_CASE_ALIASES = {"nomn": "nom", "gent": "gen", "datv": "dat", "accs": "acc", "ablt": "inst", "loct": "prep"}
_TAG_GENDER = {"nm": "masc", "nf": "femn", "nn": "neut"}
_MANUAL_TAGS = {"скряга": "nc"}
_MANUAL_SKIP = {"напряг"}
# Typos, names, and expressions the analysis could not tell from vocabulary.
# Keep in sync with mining/2026-11-15-fixes.json; authoring them again would
# re-create the notes mine-fix deleted.
_DELETE_LEMMAS = {
    "сабак",
    "бырой",
    "вспомнать",
    "ньютон",
    "обратилить",
    "обьяснить",
    "прорывь",
    "роуз",
    "скотний",
    "токий",
    "утикл",
    "воздушний",
    "жить-быть",
}
_MANUAL_FORMS = {
    "слизень": {
        "nom": "слизень",
        "gen": "слизня",
        "dat": "слизню",
        "acc": "слизня",
        "inst": "слизнем",
        "prep": "слизне",
    },
    "напряг": {
        "nom": "напряг",
        "gen": "напряга",
        "dat": "напрягу",
        "acc": "напряг",
        "inst": "напрягом",
        "prep": "напряге",
    },
    "забрало": {
        "nom": "забрало",
        "gen": "забрала",
        "dat": "забралу",
        "acc": "забрало",
        "inst": "забралом",
        "prep": "забрале",
    },
}


def _grammemes(word: str) -> set[str]:
    parses = analyzer().parse(word)
    return {str(gram) for gram in parses[0].tag.grammemes} if parses else set()


def _predicative(word: str) -> bool:
    return "Prdx" in _grammemes(word)


_TAG_BRANCH = {
    "a": "ADJF",
    "a, n-": "ADJF",
    "nm": "NOUN",
    "nf": "NOUN",
    "nn": "NOUN",
    "nc": "NOUN",
    "n-": "NOUN",
    "n": "NOUN",
    "v": "VERB",
    "adv": "ADVB",
    "part": "PRCL",
    "prep": "PREP",
    "conj": "CONJ",
    "interj": "INTJ",
    "num": "NUMR",
}


def _merge_forms(forms: dict[str, str], fallback: dict[str, str]) -> None:
    for key, value in fallback.items():
        if key.startswith("pl_") and key[3:] in _CASE_ALIASES:
            forms.setdefault(f"pl_{_CASE_ALIASES[key[3:]]}", value)
        elif key in _CASE_ALIASES:
            forms.setdefault(_CASE_ALIASES[key], value)
        else:
            forms.setdefault(key, value)


def _gender_for(tag: str, candidate: Candidate, entry: Any, forms: dict[str, str]) -> str | None:
    gender = _TAG_GENDER.get(tag) or candidate.gender or (entry.gender if entry else None)
    if gender:
        return gender
    for key in ("adj_m", "past_m", "part_m"):
        if forms.get(key):
            return "masc"
    return None


def build_form_sheet(candidate: Candidate, dictionary: Dictionary) -> FormSheet:
    """Every form the templates may use, dictionary first, pymorphy second."""
    tag = candidate.tag.strip()
    branch = _TAG_BRANCH.get(tag, candidate.pos)
    entry = dictionary.lookup(candidate.lemma)
    forms: dict[str, str] = {}
    if entry is not None:
        forms.update(_dictionary_forms(entry))
    _merge_forms(forms, _pymorphy_forms(candidate.lemma, branch))
    forms.update(_MANUAL_FORMS.get(candidate.lemma, {}))
    gender = _gender_for(tag, candidate, entry, forms)
    plural_only = branch == "NOUN" and (tag == "n-" or not forms.get("nom"))
    invariant = bool(entry.indeclinable) if entry else False
    return FormSheet(
        word=strip_marks(candidate.word).strip().lower(),
        pos=branch,
        gender=gender,
        forms=forms,
        branch=branch,
        invariant=invariant
        or (branch == "NOUN" and plural_only)
        or branch in {"ADVB", "PRCL", "PREP", "CONJ", "INTJ", "NUMR", "NPRO"},
        predicative=_predicative(candidate.lemma) if branch == "ADVB" else False,
        plural_only=plural_only,
        transitive="tran" in _grammemes(candidate.lemma),
    )


def _add(pool: list[Draft], ru: str, en: str) -> None:
    ru = ru.strip()
    en = en.strip()
    if not ru or not en:
        return
    if len(ru) > MAX_CHARS or len(ru.split()) > MAX_WORDS:
        return
    if any(item.ru == ru or item.en == en for item in pool):
        return
    pool.append(Draft(ru=ru, en=en))


_CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]+")


def _english_gloss(meaning: str) -> str:
    """A gloss safe for the English side of a card.

    Some OpenRussian entries are themselves Russian descriptions
    (``Adjective of топливо``); Anki shows the English side under the
    sentence, and Cyrillic there is noise at best and a gate finding at
    worst.  Keep the English part, fall back to ``good``.
    """
    text = re.sub(r"\([^)]*[А-Яа-яЁё][^)]*\)", "", meaning)
    text = _CYRILLIC_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip(" ,;.-")
    if not text or text.lower().startswith("adjective of"):
        return "good"
    return text


# lucidlint: ignore complexity the branches are the six Russian noun classes
def _noun_pool(candidate: Candidate, sheet: FormSheet, gloss: str) -> list[Draft]:
    """The noun frames: invariant, gendered nc, plural-only, and the cases."""
    pool: list[Draft] = []
    if sheet.invariant:
        word = sheet.get("nom") or sheet.word
        _add(pool, f"Это хороший {word}.", f"This is a good {gloss}.")
        _add(pool, f"Я вижу {word}.", f"I see the {gloss}.")
        _add(pool, f"Мы говорим о {word}.", f"We talk about the {gloss}.")
        return pool
    if candidate.tag == "nc":
        nom = sheet.get("nom") or sheet.word
        gen = sheet.get("gen") or nom
        # lucidlint: ignore duplicate-block each noun class has its own three argument frames
        _add(pool, f"Этот хороший {nom} пришёл.", f"This good {gloss} (male) came.")
        _add(pool, f"Эта хорошая {nom} пришла.", f"This good {gloss} (female) came.")
        _add(pool, f"У меня нет {gen}.", f"I don't have a {gloss}.")
        return pool
    if sheet.plural_only:
        nom = sheet.get("pl_nom") or sheet.word
        gen = sheet.get("pl_gen") or nom
        acc = sheet.get("pl_acc") or nom
        _add(pool, f"Это хорошие {nom}.", f"These are good {gloss}.")
        _add(pool, f"У меня нет {gen}.", f"I don't have any {gloss}.")
        _add(pool, f"Я вижу {acc}.", f"I see the {gloss}.")
        return pool
    adjective = {"masc": "хороший", "femn": "хорошая", "neut": "хорошее"}.get(sheet.gender or "masc", "хороший")
    nom = sheet.get("nom")
    if nom:
        _add(pool, f"Это {adjective} {nom}.", f"This is a good {gloss}.")
    for role, template, english in (
        ("gen", "У меня нет {form}.", f"I don't have a {gloss}."),
        ("acc", "Я вижу {form}.", f"I see the {gloss}."),
        ("prep", "Мы говорим о {form}.", f"We talk about the {gloss}."),
        ("inst", "Он гордится {form}.", f"He is proud of the {gloss}."),
        ("dat", "Я дал это {form}.", f"I gave it to the {gloss}."),
    ):
        form = sheet.get(role)
        if form:
            _add(pool, template.format(form=form), english)
    return pool


def _add_roles(pool: list[Draft], sheet: FormSheet, roles: tuple[tuple[str, str, str], ...]) -> None:
    """Add one sentence per role whose form the sheet carries."""
    for role, template, english in roles:
        form = sheet.get(role)
        if form:
            _add(pool, template.format(form=form), english)


_ADVERB_FRAMES = {
    True: (
        ("Здесь {word}.", "It is {gloss} here."),
        ("Сегодня {word}.", "Today it is {gloss}."),
        ("Мне {word}.", "I feel {gloss}."),
    ),
    False: (
        ("Он сделал это {word}.", "He did it {gloss}."),
        ("Это {word}.", "It is {gloss}."),
        ("Они сделали это {word}.", "They did it {gloss}."),
    ),
}


_THREE_FRAMES = {
    "PRCL": (
        ("Это {word} пример.", "This is {gloss} an example."),
        ("Он {word} пришёл.", "He {gloss} came."),
        ("Мы {word} устали.", "We {gloss} got tired."),
    ),
    "CONJ": (
        ("Он устал, {word} сильно.", "He was tired, {gloss} very much."),
        ("Он пришёл, {word} рано.", "He came, {gloss} early."),
        ("Она сказала это, {word} уверенно.", "She said it, {gloss} confidently."),
    ),
    "PREP": (
        ("Это было {word} меня.", "It was {gloss} me."),
        ("Он сказал это {word} меня.", "He said it {gloss} me."),
        ("Мы говорили {word} тебя.", "We talked {gloss} you."),
    ),
    "INTJ": (
        ("{word}, это больно.", "{gloss}, it hurts."),
        ("{word}, как красиво.", "{gloss}, how beautiful."),
        ("{word}, я устал.", "{gloss}, I am tired."),
    ),
    "NUMR": (
        ("Это {word}.", "This is {gloss}."),
        ("Он сказал: {word}.", "He said: {gloss}."),
        ("Число — {word}.", "The number is {gloss}."),
    ),
    "NPRO": (
        ("Это {word}.", "This is {gloss}."),
        ("Он сказал это {word}.", "He said it {gloss}."),
        ("Мы говорили {word}.", "We talked {gloss}."),
    ),
}


def generate_pool(candidate: Candidate, sheet: FormSheet) -> list[Draft]:
    """A pool of grammatical short sentences; selection picks the contrasts."""
    pool: list[Draft] = []
    gloss = _english_gloss(candidate.meaning)
    if sheet.branch == "NOUN":
        return _noun_pool(candidate, sheet, gloss)
    if sheet.branch == "PRTF":
        _add_roles(
            pool,
            sheet,
            (
                ("part_m", "Он {form}.", f"He is {gloss}."),
                ("part_f", "Она {form}.", f"She is {gloss}."),
                ("part_pl", "Они {form}.", f"They are {gloss}."),
            ),
        )
        if not pool:
            _add(pool, f"Это {sheet.word}.", f"This is {gloss}.")
            _add(pool, f"Он {sheet.word}.", f"He is {gloss}.")
            _add(pool, f"Они {sheet.word}.", f"They are {gloss}.")
        return pool
    if sheet.branch in {"VERB", "INFN"}:
        obj = " это" if sheet.transitive else ""
        _add_roles(
            pool,
            sheet,
            (
                ("past_m", "Вчера он {form}" + obj + ".", "Yesterday he did it."),
                ("past_f", "Вчера она {form}" + obj + ".", "Yesterday she did it."),
                ("past_pl", "Вчера они {form}" + obj + ".", "Yesterday they did it."),
                ("pres1", "Я {form}" + obj + " каждый день.", "Every day I do it."),
                ("pres2", "Ты {form}" + obj + " каждый день.", "Every day you do it."),
                ("pres3", "Он {form}" + obj + " каждый день.", "Every day he does it."),
                ("imp_sg", "Пожалуйста, {form}" + obj + ".", "Please do it."),
            ),
        )
        return pool
    if sheet.branch in {"ADJF", "ADJS"}:
        _add_roles(
            pool,
            sheet,
            (
                ("short_m", "Он {form}.", f"He is {gloss}."),
                ("short_f", "Она {form}.", f"She is {gloss}."),
                ("short_pl", "Они {form}.", f"They are {gloss}."),
                ("adj_m", "Это {form} дом.", f"This is a {gloss} house."),
                ("adj_f", "Это {form} книга.", f"This is a {gloss} book."),
                ("adj_n", "Это {form} окно.", f"This is a {gloss} window."),
            ),
        )
        return pool
    frames = _THREE_FRAMES.get(sheet.branch)
    if frames:
        for ru, en in frames:
            _add(pool, ru.format(word=sheet.word), en.format(gloss=gloss))
        return pool
    # Adverbs and anything invariant: three contexts, no form contrast.
    for ru, en in _ADVERB_FRAMES[sheet.predicative]:
        _add(pool, ru.format(word=sheet.word), en.format(gloss=gloss))
    return pool


def _mined_first_usable(candidate: Candidate, mined: Any) -> bool:
    """The mined sentence can stand as the first example without authoring."""
    return not candidate.needs_authored_first and bool(mined.ru.strip()) and mined.ru.strip() != candidate.word


def _synthetic_fields(candidate: Candidate, first_ru: str, first_en: str) -> dict[str, str]:
    return {
        "Word": candidate.word,
        "Tag": candidate.tag,
        "Meaning": candidate.meaning,
        "First Exs": first_ru,
        "First Tra": first_en,
        "Second Exs": "",
        "Second Tra": "",
        "Third Exs": "",
        "Third Tra": "",
        "Fourth Exs": "",
        "Fourth Tra": "",
    }


@dataclass(frozen=True)
class SelectionContext:
    """The slots and field state one selection pass searches against."""

    slots: list[int]
    fields: dict[str, str]
    first_ru: str = ""
    first_en: str = ""


def _select(
    candidate: Candidate,
    sheet: FormSheet,
    pool: list[Draft],
    context: SelectionContext,
) -> tuple[tuple[Sentence, ...] | None, list[str]]:
    findings: list[str] = []
    if not context.slots:
        return (), findings
    if context.first_ru and not contains_lemma(context.first_ru, candidate.lemma):
        findings.append(f"{candidate.lemma}: mined sentence has no form of the lemma")
    combos = list(itertools.combinations(pool, len(context.slots)))
    if pool and len(pool) >= len(context.slots):
        # The first draft carries the gender agreement (noun/adjective) or
        # the primary past form (verb); keep it in front of the search.
        combos.sort(key=lambda combo: pool[0] not in combo)
    for combo in combos:
        sentences = tuple(
            Sentence(slot=slot, ru=draft.ru, en=draft.en) for slot, draft in zip(context.slots, combo, strict=True)
        )
        sentence_set = SentenceSet(
            note_id=(candidate.target_note_id or 0) if candidate.classification == "WEAK" else 0,
            word=candidate.word,
            sentences=sentences,
            lemma=candidate.lemma,
            pos=candidate.pos,
            invariant=sheet.invariant,
        )
        combo_findings = validate(sentence_set, context.fields)
        if not combo_findings:
            return sentences, findings
        findings = [str(finding) for finding in combo_findings[:3]]
    if not findings:
        findings.append(f"{candidate.lemma}: no combination passed the quality gate")
    return None, findings


# lucidlint: ignore complexity the loop is the documented batch authoring policy
def author_candidates(
    candidates: list[Candidate],
    dictionary: Dictionary,
    fields_by_note: dict[int, dict[str, str]],
) -> AuthorResult:
    """Author every candidate; skip full WEAK notes and ungateable lemmas."""
    sets: list[MiningSet] = []
    findings: list[str] = []
    skipped_full: list[str] = []
    skipped_nonword: list[str] = []
    for candidate in candidates:
        if candidate.lemma in _DELETE_LEMMAS:
            skipped_nonword.append(candidate.lemma)
            continue
        if candidate.lemma in _MANUAL_SKIP:
            findings.append(f"{candidate.word}: needs a manual card (pymorphy has no noun paradigm)")
            continue
        candidate = replace(candidate, tag=_MANUAL_TAGS.get(candidate.lemma, candidate.tag))
        if candidate.classification == "WEAK":
            note_id = candidate.target_note_id
            fields = fields_by_note.get(note_id) if note_id is not None else None
            if fields is None:
                findings.append(f"{candidate.lemma}: target note {note_id} not found")
                continue
            slots = free_slots(fields)
            if not slots:
                skipped_full.append(candidate.lemma)
                continue
        else:
            fields = None
            slots = [2, 3, 4]
        sheet = build_form_sheet(candidate, dictionary)
        pool = generate_pool(candidate, sheet)
        first_ru = ""
        first_en = ""
        if candidate.classification == "GAP":
            mined = candidate.best
            if _mined_first_usable(candidate, mined):
                first_ru, first_en = mined.ru.strip(), mined.en.strip() or "Mined example."
            else:
                if not pool:
                    findings.append(f"{candidate.lemma}: no pool for an authored first example")
                    continue
                # Keep the gender-marked nominative draft in the contrast
                # pool; use the last draft as the authored first example.
                first = pool.pop()
                first_ru, first_en = first.ru, first.en
            fields = _synthetic_fields(candidate, first_ru, first_en)
        sentences = None
        combo_findings: list[str] = []
        for count in range(len(slots), 0, -1):
            sentences, combo_findings = _select(
                candidate,
                sheet,
                pool,
                SelectionContext(
                    slots=slots[:count],
                    fields=fields or {},
                    first_ru=first_ru,
                    first_en=first_en,
                ),
            )
            if sentences is not None:
                break
        if sentences is None:
            findings.extend(combo_findings)
            continue
        sets.append(
            MiningSet(
                lemma=candidate.lemma,
                word=candidate.word,
                tag=candidate.tag,
                meaning=candidate.meaning,
                classification=candidate.classification,
                note_id=candidate.target_note_id if candidate.classification == "WEAK" else None,
                first_ru=first_ru,
                first_en=first_en,
                sentences=sentences,
                pos=candidate.pos,
                invariant=sheet.invariant,
            )
        )
    stats = {
        "candidates": len(candidates),
        "authored": len(sets),
        "findings": len(findings),
        "skipped_full": len(skipped_full),
        "skipped_nonword": len(skipped_nonword),
        "gap": sum(1 for item in sets if item.classification == "GAP"),
        "weak": sum(1 for item in sets if item.classification == "WEAK"),
    }
    return AuthorResult(
        sets=tuple(sets),
        findings=tuple(findings),
        skipped_full=tuple(skipped_full),
        skipped_nonword=tuple(skipped_nonword),
        stats=stats,
    )
