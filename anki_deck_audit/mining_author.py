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
from typing import Any, NamedTuple, TypedDict

from anki_deck_audit.dictionary import Dictionary
from anki_deck_audit.mining import Mining
from anki_deck_audit.morphology import Morphology
from anki_deck_audit.sentences import Sentences


@dataclass(frozen=True)
class MiningAuthor:
    """The contrast-sentence author for mining candidates."""

    lang: str = "ru"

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

    class SentencePayload(TypedDict):
        slot: int
        ru: str
        en: str

    class Payload(TypedDict):
        lemma: str
        word: str
        tag: str
        meaning: str
        classification: str
        note_id: int | None
        first_ru: str
        first_en: str
        sentences: list[Any]
        pos: str
        invariant: bool
        trusted: bool

    class AuthorStats(TypedDict):
        candidates: int
        authored: int
        findings: int
        skipped_full: int
        skipped_nonword: int
        gap: int
        weak: int

    class Selection(NamedTuple):
        sentences: tuple[Sentences.Sentence, ...] | None
        findings: list[str]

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
        sentences: tuple[Sentences.Sentence, ...]
        pos: str = ""
        invariant: bool = False
        trusted: bool = False

        @classmethod
        def from_payload(cls, payload: MiningAuthor.Payload) -> MiningAuthor.MiningSet:
            return cls(
                lemma=str(payload["lemma"]),
                word=str(payload["word"]),
                tag=str(payload["tag"]),
                meaning=str(payload["meaning"]),
                classification=str(payload["classification"]),
                note_id=int(payload["note_id"]) if payload.get("note_id") is not None else None,
                first_ru=str(payload.get("first_ru", "")),
                first_en=str(payload.get("first_en", "")),
                sentences=tuple(Sentences.Sentence.from_mapping(item) for item in payload.get("sentences", [])),
                pos=str(payload.get("pos", "")),
                invariant=bool(payload.get("invariant", False)),
                trusted=bool(payload.get("trusted", False)),
            )

        def to_payload(self) -> MiningAuthor.Payload:
            return MiningAuthor.Payload(
                lemma=self.lemma,
                word=self.word,
                tag=self.tag,
                meaning=self.meaning,
                classification=self.classification,
                note_id=self.note_id,
                first_ru=self.first_ru,
                first_en=self.first_en,
                pos=self.pos,
                invariant=self.invariant,
                trusted=self.trusted,
                sentences=[
                    MiningAuthor.SentencePayload(slot=sentence.slot, ru=sentence.ru, en=sentence.en)
                    for sentence in self.sentences
                ],
            )

    @dataclass(frozen=True)
    class AuthorResult:
        sets: tuple[MiningAuthor.MiningSet, ...]
        findings: tuple[str, ...]
        skipped_full: tuple[str, ...]
        skipped_nonword: tuple[str, ...]
        stats: MiningAuthor.AuthorStats

    @staticmethod
    def load_candidates(path: Path) -> list[Mining.Candidate]:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return [Mining.Candidate.from_payload(item) for item in payload["candidates"]]

    @staticmethod
    def _clean_form(value: str) -> str:
        """The dictionary sometimes lists variants comma-separated; keep one."""
        return Dictionary.strip_marks(value).split(",")[0].strip()

    @staticmethod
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
                forms[role] = MiningAuthor._clean_form(value)
        return forms

    class PosFamily(dict[str, set[str]]):
        """POS -> its pymorphy family."""

    class FormSet(dict[str, str]):
        """One manually curated form table."""

        def __init__(self, **values: str) -> None:
            super().__init__(values)

    class ManualForms(dict[str, "MiningAuthor.FormSet"]):
        """Lemma -> manually curated forms."""

    class Frame(NamedTuple):
        ru: str
        en: str

    class TagFrames(dict[str, tuple["MiningAuthor.Frame", ...]]):
        """Tag -> its three sentence frames."""

    class PredicativeFrames(dict[bool, tuple["MiningAuthor.Frame", ...]]):
        """Whether the word is predicative -> its three adverb frames."""

    class SyntheticFields(dict[str, str]):
        """The first-example-only field patch."""

    class NounForms(NamedTuple):
        nom: str
        gen: str
        acc: str

    _SHORT_GENDER = {"masc": "m", "femn": "f", "neut": "n"}
    _POS_FAMILY = PosFamily()
    _POS_FAMILY["NOUN"] = {"NOUN"}
    _POS_FAMILY["VERB"] = {"INFN", "VERB"}
    _POS_FAMILY["INFN"] = {"INFN", "VERB"}
    _POS_FAMILY["ADJF"] = {"ADJF", "ADJS"}
    _POS_FAMILY["ADJS"] = {"ADJF", "ADJS"}
    _POS_FAMILY["PRTF"] = {"PRTF"}

    @staticmethod
    def _set_numbered(forms: dict[str, str], prefix: str, tag: Any, text: str, gender: str) -> None:
        """Store a form under ``<prefix>pl`` or ``<prefix><gender>``."""
        if tag.number == "plur":
            forms.setdefault(f"{prefix}pl", text)
        elif gender:
            forms.setdefault(f"{prefix}{gender}", text)

    @staticmethod
    def _noun_form(forms: dict[str, str], tag: Any, text: str) -> None:
        if tag.number == "plur":
            forms.setdefault(f"pl_{tag.case or 'nomn'}", text)
        elif tag.case:
            forms.setdefault(tag.case, text)

    @staticmethod
    def _verb_form(forms: dict[str, str], tag: Any, text: str, gender: str) -> None:
        if tag.tense == "past":
            MiningAuthor._set_numbered(forms, "past_", tag, text, gender)
        elif tag.person:
            person = str(tag.person).replace("per", "")
            suffix = "_pl" if tag.number == "plur" else ""
            forms.setdefault(f"pres{person}{suffix}", text)

    @staticmethod
    def _adj_form(forms: dict[str, str], form_pos: str, tag: Any, text: str, gender: str) -> None:
        if form_pos == "ADJS":
            MiningAuthor._set_numbered(forms, "short_", tag, text, gender)
        elif tag.case == "nomn":
            MiningAuthor._set_numbered(forms, "adj_", tag, text, gender)

    @staticmethod
    def _form_for_pos(forms: dict[str, str], form_pos: str, tag: Any, text: str, gender: str) -> None:
        arms = (
            ({"NOUN"}, lambda: MiningAuthor._noun_form(forms, tag, text)),
            ({"VERB", "INFN"}, lambda: MiningAuthor._verb_form(forms, tag, text, gender)),
            ({"ADJF", "ADJS"}, lambda: MiningAuthor._adj_form(forms, form_pos, tag, text, gender)),
            ({"PRTF"}, lambda: MiningAuthor._set_numbered(forms, "part_", tag, text, gender)),
        )
        for positions, handler in arms:
            if form_pos in positions:
                handler()
                return

    @staticmethod
    def _pymorphy_forms(word: str, pos: str) -> dict[str, str]:
        forms: dict[str, str] = {}
        parses = Morphology.analyzer().parse(Dictionary.strip_marks(word))
        if not parses:
            return forms
        preferred = MiningAuthor._POS_FAMILY.get(pos, set())
        parsed = next((item for item in parses if str(item.tag.POS) in preferred), parses[0])
        for form in parsed.lexeme:
            tag = form.tag
            if tag.POS is None or not form.word:
                continue
            text = MiningAuthor._clean_form(form.word)
            gender = MiningAuthor._SHORT_GENDER.get(tag.gender or "", "")
            MiningAuthor._form_for_pos(forms, str(tag.POS), tag, text, gender)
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
    _MANUAL_FORMS = ManualForms()
    _MANUAL_FORMS["слизень"] = FormSet(
        nom="слизень", gen="слизня", dat="слизню", acc="слизня", inst="слизнем", prep="слизне"
    )
    _MANUAL_FORMS["напряг"] = FormSet(
        nom="напряг", gen="напряга", dat="напрягу", acc="напряг", inst="напрягом", prep="напряге"
    )
    _MANUAL_FORMS["забрало"] = FormSet(
        nom="забрало", gen="забрала", dat="забралу", acc="забрало", inst="забралом", prep="забрале"
    )

    @staticmethod
    def _grammemes(word: str) -> set[str]:
        parses = Morphology.analyzer().parse(word)
        return {str(gram) for gram in parses[0].tag.grammemes} if parses else set()

    @staticmethod
    def _predicative(word: str) -> bool:
        return "Prdx" in MiningAuthor._grammemes(word)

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

    @staticmethod
    def _merge_forms(forms: dict[str, str], fallback: dict[str, str]) -> None:
        for key, value in fallback.items():
            if key.startswith("pl_") and key[3:] in MiningAuthor._CASE_ALIASES:
                forms.setdefault(f"pl_{MiningAuthor._CASE_ALIASES[key[3:]]}", value)
            elif key in MiningAuthor._CASE_ALIASES:
                forms.setdefault(MiningAuthor._CASE_ALIASES[key], value)
            else:
                forms.setdefault(key, value)

    @staticmethod
    def _gender_for(tag: str, candidate: Mining.Candidate, entry: Any, forms: dict[str, str]) -> str | None:
        gender = MiningAuthor._TAG_GENDER.get(tag) or candidate.gender or (entry.gender if entry else None)
        if gender:
            return gender
        for key in ("adj_m", "past_m", "part_m"):
            if forms.get(key):
                return "masc"
        return None

    @staticmethod
    def build_form_sheet(candidate: Mining.Candidate, dictionary: Dictionary) -> MiningAuthor.FormSheet:
        """Every form the templates may use, dictionary first, pymorphy second."""
        tag = candidate.tag.strip()
        branch = MiningAuthor._TAG_BRANCH.get(tag, candidate.pos)
        entry = dictionary.lookup(candidate.lemma)
        forms: dict[str, str] = {}
        if entry is not None:
            forms.update(MiningAuthor._dictionary_forms(entry))
        MiningAuthor._merge_forms(forms, MiningAuthor._pymorphy_forms(candidate.lemma, branch))
        forms.update(MiningAuthor._MANUAL_FORMS.get(candidate.lemma, {}))
        gender = MiningAuthor._gender_for(tag, candidate, entry, forms)
        plural_only = branch == "NOUN" and (tag == "n-" or not forms.get("nom"))
        invariant = bool(entry.indeclinable) if entry else False
        return MiningAuthor.FormSheet(
            word=Dictionary.strip_marks(candidate.word).strip().lower(),
            pos=branch,
            gender=gender,
            forms=forms,
            branch=branch,
            invariant=invariant
            or (branch == "NOUN" and plural_only)
            or branch in {"ADVB", "PRCL", "PREP", "CONJ", "INTJ", "NUMR", "NPRO"},
            predicative=MiningAuthor._predicative(candidate.lemma) if branch == "ADVB" else False,
            plural_only=plural_only,
            transitive="tran" in MiningAuthor._grammemes(candidate.lemma),
        )

    @staticmethod
    def _add(pool: list[MiningAuthor.Draft], ru: str, en: str) -> None:
        ru = ru.strip()
        en = en.strip()
        if not ru or not en:
            return
        if len(ru) > Sentences.MAX_CHARS or len(ru.split()) > Sentences.MAX_WORDS:
            return
        if any(item.ru == ru or item.en == en for item in pool):
            return
        pool.append(MiningAuthor.Draft(ru=ru, en=en))

    _CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]+")

    @staticmethod
    def _english_gloss(meaning: str) -> str:
        """A gloss safe for the English side of a card.

        Some OpenRussian entries are themselves Russian descriptions
        (``Adjective of топливо``); Anki shows the English side under the
        sentence, and Cyrillic there is noise at best and a gate finding at
        worst.  Keep the English part, fall back to ``good``.
        """
        text = re.sub(r"\([^)]*[А-Яа-яЁё][^)]*\)", "", meaning)
        text = MiningAuthor._CYRILLIC_RE.sub("", text)
        text = re.sub(r"\s+", " ", text).strip(" ,;.-")
        if not text or text.lower().startswith("adjective of"):
            return "good"
        return text

    @staticmethod
    def _noun_forms(sheet: MiningAuthor.FormSheet, nom_key: str, gen_key: str, acc_key: str) -> MiningAuthor.NounForms:
        nom = sheet.get(nom_key) or sheet.word
        gen = sheet.get(gen_key) or nom
        acc = sheet.get(acc_key) or nom
        return MiningAuthor.NounForms(nom=nom, gen=gen, acc=acc)

    @staticmethod
    def _add_drafts(pool: list[MiningAuthor.Draft], drafts: tuple[MiningAuthor.Draft, ...]) -> None:
        for draft in drafts:
            MiningAuthor._add(pool, draft.ru, draft.en)

    @staticmethod
    def _noun_pool(candidate: Mining.Candidate, sheet: MiningAuthor.FormSheet, gloss: str) -> list[MiningAuthor.Draft]:
        """The noun frames: invariant, gendered nc, plural-only, and the cases."""
        pool: list[MiningAuthor.Draft] = []
        if sheet.invariant:
            word = sheet.get("nom") or sheet.word
            MiningAuthor._add_drafts(
                pool,
                (
                    MiningAuthor.Draft(ru=f"Это хороший {word}.", en=f"This is a good {gloss}."),
                    MiningAuthor.Draft(ru=f"Я вижу {word}.", en=f"I see the {gloss}."),
                    MiningAuthor.Draft(ru=f"Мы говорим о {word}.", en=f"We talk about the {gloss}."),
                ),
            )
            return pool
        if candidate.tag == "nc" or sheet.plural_only:
            keys = ("nom", "gen", "acc") if candidate.tag == "nc" else ("pl_nom", "pl_gen", "pl_acc")
            forms = MiningAuthor._noun_forms(sheet, *keys)
            frames = MiningAuthor._NC_FRAMES if candidate.tag == "nc" else MiningAuthor._PLURAL_FRAMES
            MiningAuthor._add_drafts(
                pool,
                tuple(
                    MiningAuthor.Draft(
                        ru=frame.ru.format(nom=forms.nom, gen=forms.gen, acc=forms.acc),
                        en=frame.en.format(gloss=gloss),
                    )
                    for frame in frames
                ),
            )
            return pool
        adjective = {"masc": "хороший", "femn": "хорошая", "neut": "хорошее"}.get(sheet.gender or "masc", "хороший")
        nom = sheet.get("nom")
        if nom:
            MiningAuthor._add(pool, f"Это {adjective} {nom}.", f"This is a good {gloss}.")
        for role, template, english in (
            ("gen", "У меня нет {form}.", f"I don't have a {gloss}."),
            ("acc", "Я вижу {form}.", f"I see the {gloss}."),
            ("prep", "Мы говорим о {form}.", f"We talk about the {gloss}."),
            ("inst", "Он гордится {form}.", f"He is proud of the {gloss}."),
            ("dat", "Я дал это {form}.", f"I gave it to the {gloss}."),
        ):
            form = sheet.get(role)
            if form:
                MiningAuthor._add(pool, template.format(form=form), english)
        return pool

    @staticmethod
    def _add_roles(
        pool: list[MiningAuthor.Draft], sheet: MiningAuthor.FormSheet, roles: tuple[tuple[str, str, str], ...]
    ) -> None:
        """Add one sentence per role whose form the sheet carries."""
        for role, template, english in roles:
            form = sheet.get(role)
            if form:
                MiningAuthor._add(pool, template.format(form=form), english)

    _ADVERB_FRAMES = PredicativeFrames()
    _ADVERB_FRAMES[True] = (
        Frame(ru="Здесь {word}.", en="It is {gloss} here."),
        Frame(ru="Сегодня {word}.", en="Today it is {gloss}."),
        Frame(ru="Мне {word}.", en="I feel {gloss}."),
    )
    _ADVERB_FRAMES[False] = (
        Frame(ru="Он сделал это {word}.", en="He did it {gloss}."),
        Frame(ru="Это {word}.", en="It is {gloss}."),
        Frame(ru="Они сделали это {word}.", en="They did it {gloss}."),
    )

    _THREE_FRAMES = TagFrames()
    _THREE_FRAMES["PRCL"] = (
        Frame(ru="Это {word} пример.", en="This is {gloss} an example."),
        Frame(ru="Он {word} пришёл.", en="He {gloss} came."),
        Frame(ru="Мы {word} устали.", en="We {gloss} got tired."),
    )
    _THREE_FRAMES["CONJ"] = (
        Frame(ru="Он устал, {word} сильно.", en="He was tired, {gloss} very much."),
        Frame(ru="Он пришёл, {word} рано.", en="He came, {gloss} early."),
        Frame(ru="Она сказала это, {word} уверенно.", en="She said it, {gloss} confidently."),
    )
    _THREE_FRAMES["PREP"] = (
        Frame(ru="Это было {word} меня.", en="It was {gloss} me."),
        Frame(ru="Он сказал это {word} меня.", en="He said it {gloss} me."),
        Frame(ru="Мы говорили {word} тебя.", en="We talked {gloss} you."),
    )
    _THREE_FRAMES["INTJ"] = (
        Frame(ru="{word}, это больно.", en="{gloss}, it hurts."),
        Frame(ru="{word}, как красиво.", en="{gloss}, how beautiful."),
        Frame(ru="{word}, я устал.", en="{gloss}, I am tired."),
    )
    _THREE_FRAMES["NUMR"] = (
        Frame(ru="Это {word}.", en="This is {gloss}."),
        Frame(ru="Он сказал: {word}.", en="He said: {gloss}."),
        Frame(ru="Число — {word}.", en="The number is {gloss}."),
    )
    _THREE_FRAMES["NPRO"] = (
        Frame(ru="Это {word}.", en="This is {gloss}."),
        Frame(ru="Он сказал это {word}.", en="He said it {gloss}."),
        Frame(ru="Мы говорили {word}.", en="We talked {gloss}."),
    )

    _NC_FRAMES = (
        Frame(ru="Этот хороший {nom} пришёл.", en="This good {gloss} (male) came."),
        Frame(ru="Эта хорошая {nom} пришла.", en="This good {gloss} (female) came."),
        Frame(ru="У меня нет {gen}.", en="I don't have a {gloss}."),
    )
    _PLURAL_FRAMES = (
        Frame(ru="Это хорошие {nom}.", en="These are good {gloss}."),
        Frame(ru="У меня нет {gen}.", en="I don't have any {gloss}."),
        Frame(ru="Я вижу {acc}.", en="I see the {gloss}."),
    )

    @staticmethod
    def generate_pool(candidate: Mining.Candidate, sheet: MiningAuthor.FormSheet) -> list[MiningAuthor.Draft]:
        """A pool of grammatical short sentences; selection picks the contrasts."""
        pool: list[MiningAuthor.Draft] = []
        gloss = MiningAuthor._english_gloss(candidate.meaning)
        if sheet.branch == "NOUN":
            return MiningAuthor._noun_pool(candidate, sheet, gloss)
        if sheet.branch == "PRTF":
            MiningAuthor._add_roles(
                pool,
                sheet,
                (
                    ("part_m", "Он {form}.", f"He is {gloss}."),
                    ("part_f", "Она {form}.", f"She is {gloss}."),
                    ("part_pl", "Они {form}.", f"They are {gloss}."),
                ),
            )
            if not pool:
                MiningAuthor._add(pool, f"Это {sheet.word}.", f"This is {gloss}.")
                MiningAuthor._add(pool, f"Он {sheet.word}.", f"He is {gloss}.")
                MiningAuthor._add(pool, f"Они {sheet.word}.", f"They are {gloss}.")
            return pool
        if sheet.branch in {"VERB", "INFN"}:
            obj = " это" if sheet.transitive else ""
            MiningAuthor._add_roles(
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
            MiningAuthor._add_roles(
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
        frames = MiningAuthor._THREE_FRAMES.get(sheet.branch)
        if frames:
            for frame in frames:
                MiningAuthor._add(pool, frame.ru.format(word=sheet.word), frame.en.format(gloss=gloss))
            return pool
        # Adverbs and anything invariant: three contexts, no form contrast.
        for frame in MiningAuthor._ADVERB_FRAMES[sheet.predicative]:
            MiningAuthor._add(pool, frame.ru.format(word=sheet.word), frame.en.format(gloss=gloss))
        return pool

    @staticmethod
    def _mined_first_usable(candidate: Mining.Candidate, mined: Any) -> bool:
        """The mined sentence can stand as the first example without authoring."""
        return not candidate.needs_authored_first and bool(mined.ru.strip()) and mined.ru.strip() != candidate.word

    @staticmethod
    def _synthetic_fields(candidate: Mining.Candidate, first_ru: str, first_en: str) -> MiningAuthor.SyntheticFields:
        fields = MiningAuthor.SyntheticFields()
        fields["Word"] = candidate.word
        fields["Tag"] = candidate.tag
        fields["Meaning"] = candidate.meaning
        fields["First Exs"] = first_ru
        fields["First Tra"] = first_en
        for slot in ("Second", "Third", "Fourth"):
            fields[f"{slot} Exs"] = ""
            fields[f"{slot} Tra"] = ""
        return fields

    @dataclass(frozen=True)
    class SelectionContext:
        """The slots and field state one selection pass searches against."""

        slots: list[int]
        fields: dict[str, str]
        first_ru: str = ""
        first_en: str = ""

    @staticmethod
    def _select(
        candidate: Mining.Candidate,
        sheet: MiningAuthor.FormSheet,
        pool: list[MiningAuthor.Draft],
        context: MiningAuthor.SelectionContext,
    ) -> MiningAuthor.Selection:
        findings: list[str] = []
        if not context.slots:
            return MiningAuthor.Selection(sentences=(), findings=findings)
        if context.first_ru and not Mining.contains_lemma(context.first_ru, candidate.lemma):
            findings.append(f"{candidate.lemma}: mined sentence has no form of the lemma")
        combos = list(itertools.combinations(pool, len(context.slots)))
        if pool and len(pool) >= len(context.slots):
            # The first draft carries the gender agreement (noun/adjective) or
            # the primary past form (verb); keep it in front of the search.
            combos.sort(key=lambda combo: pool[0] not in combo)
        for combo in combos:
            sentences = tuple(
                Sentences.Sentence(slot=slot, ru=draft.ru, en=draft.en)
                for slot, draft in zip(context.slots, combo, strict=True)
            )
            sentence_set = Sentences.SentenceSet(
                note_id=(candidate.target_note_id or 0) if candidate.classification == "WEAK" else 0,
                word=candidate.word,
                sentences=sentences,
                lemma=candidate.lemma,
                pos=candidate.pos,
                invariant=sheet.invariant,
            )
            combo_findings = sentence_set.validate(context.fields)
            if not combo_findings:
                return MiningAuthor.Selection(sentences=sentences, findings=findings)
            findings = [str(finding) for finding in combo_findings[:3]]
        if not findings:
            findings.append(f"{candidate.lemma}: no combination passed the quality gate")
        return MiningAuthor.Selection(sentences=None, findings=findings)

    @staticmethod
    def author_candidates(
        candidates: list[Mining.Candidate],
        dictionary: Dictionary,
        fields_by_note: dict[int, dict[str, str]],
    ) -> MiningAuthor.AuthorResult:
        """Author every candidate; skip full WEAK notes and ungateable lemmas."""
        sets: list[MiningAuthor.MiningSet] = []
        findings: list[str] = []
        skipped_full: list[str] = []
        skipped_nonword: list[str] = []
        for candidate in candidates:
            if candidate.lemma in MiningAuthor._DELETE_LEMMAS:
                skipped_nonword.append(candidate.lemma)
                continue
            if candidate.lemma in MiningAuthor._MANUAL_SKIP:
                findings.append(f"{candidate.word}: needs a manual card (pymorphy has no noun paradigm)")
                continue
            candidate = replace(candidate, tag=MiningAuthor._MANUAL_TAGS.get(candidate.lemma, candidate.tag))
            if candidate.classification == "WEAK":
                note_id = candidate.target_note_id
                fields = fields_by_note.get(note_id) if note_id is not None else None
                if fields is None:
                    findings.append(f"{candidate.lemma}: target note {note_id} not found")
                    continue
                slots = Sentences.free_slots(fields)
                if not slots:
                    skipped_full.append(candidate.lemma)
                    continue
            else:
                fields = None
                slots = [2, 3, 4]
            sheet = MiningAuthor.build_form_sheet(candidate, dictionary)
            pool = MiningAuthor.generate_pool(candidate, sheet)
            first_ru = ""
            first_en = ""
            if candidate.classification == "GAP":
                mined = candidate.best
                if MiningAuthor._mined_first_usable(candidate, mined):
                    first_ru, first_en = mined.ru.strip(), mined.en.strip() or "Mined example."
                else:
                    if not pool:
                        findings.append(f"{candidate.lemma}: no pool for an authored first example")
                        continue
                    # Keep the gender-marked nominative draft in the contrast
                    # pool; use the last draft as the authored first example.
                    first = pool.pop()
                    first_ru, first_en = first.ru, first.en
                fields = MiningAuthor._synthetic_fields(candidate, first_ru, first_en)
            sentences = None
            combo_findings: list[str] = []
            for count in range(len(slots), 0, -1):
                sentences, combo_findings = MiningAuthor._select(
                    candidate,
                    sheet,
                    pool,
                    MiningAuthor.SelectionContext(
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
                MiningAuthor.MiningSet(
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
        stats = MiningAuthor.AuthorStats(
            candidates=len(candidates),
            authored=len(sets),
            findings=len(findings),
            skipped_full=len(skipped_full),
            skipped_nonword=len(skipped_nonword),
            gap=sum(1 for item in sets if item.classification == "GAP"),
            weak=sum(1 for item in sets if item.classification == "WEAK"),
        )
        return MiningAuthor.AuthorResult(
            sets=tuple(sets),
            findings=tuple(findings),
            skipped_full=tuple(skipped_full),
            skipped_nonword=tuple(skipped_nonword),
            stats=stats,
        )
