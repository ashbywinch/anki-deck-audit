"""Remedial sentence sets for weak vocabulary notes.

A set fills the empty example slots of one ``Russian Vocabulary`` note. The
model already renders those slots as listening/speaking cards, so the only
authored data is Russian sentence + English translation per slot. This module
is the model, the loader, and the *pure* quality gate: it never talks to
Anki. Applying a set is :mod:`anki_deck_audit.remedy`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from anki_deck_audit.batch import load_sets
from anki_deck_audit.morph import Word, lemma, paradigm, read_tokens, readings

SENTENCE_SLOTS = (2, 3, 4)
MAX_CHARS = 48
MAX_WORDS = 9
MAX_DISTINCT_FORMS = 3
INVARIANT_POS = frozenset({"ADVB", "PRED", "COMP", "PREP", "CONJ", "PRCL", "INTJ", "NUMR"})
GENDER_TAGS = {"nm": "masc", "nf": "femn", "nn": "neut"}
COMMON_GENDER_TAGS = frozenset({"nc"})
NOUN_TAGS = frozenset({"nm", "nf", "nn", "nc", "n-", "n"})
ADJECTIVE_TAGS = frozenset({"a", "a, n-"})
VERB_TAGS = frozenset({"v"})
CYRILLIC = set("абвгдеёжзийклмнопрстуфхцчшщъыьэюя")


def tag_pos_family(tag: str) -> frozenset[str] | None:
    """The pymorphy3 POS family a deck tag describes, or ``None`` if unknown.

    A bare lemma is often a homograph (``мочь`` verb vs noun, ``том`` volume
    vs pronoun form); the tag decides which lexeme the examples drill.
    """
    tag = tag.strip()
    if tag in NOUN_TAGS:
        return frozenset({"NOUN"})
    if tag in ADJECTIVE_TAGS:
        return frozenset({"ADJF", "ADJS"})
    if tag in VERB_TAGS:
        return frozenset({"INFN", "VERB"})
    return None


@dataclass(frozen=True)
class SlotFields:
    """The four model fields one sentence slot owns."""

    exs: str
    tra: str
    audio: str
    length: str


SLOT_FIELDS = {
    2: SlotFields(exs="Second Exs", tra="Second Tra", audio="2nd Audio", length="Length 2"),
    3: SlotFields(exs="Third Exs", tra="Third Tra", audio="3rd Audio", length="Length 3"),
    4: SlotFields(exs="Fourth Exs", tra="Fourth Tra", audio="4th Audio", length="Length 4"),
}
ALL_EXAMPLES = ("First Exs", "Second Exs", "Third Exs", "Fourth Exs")
ALL_TRANSLATIONS = ("First Tra", "Second Tra", "Third Tra", "Fourth Tra")


@dataclass(frozen=True)
class Sentence:
    slot: int
    ru: str
    en: str

    @classmethod
    def from_mapping(cls, item: dict[str, Any]) -> Sentence:
        """One authored sentence from its JSON object."""
        return cls(slot=int(item["slot"]), ru=str(item["ru"]).strip(), en=str(item["en"]).strip())


@dataclass(frozen=True)
class SentenceSet:
    note_id: int
    word: str
    sentences: tuple[Sentence, ...]
    # Homograph overrides: душ (shower) vs душа (soul), всего (particle) vs
    # весь. Set only when the best parse is the wrong word.
    lemma: str | None = None
    pos: str | None = None
    # Indeclinable nouns (жалюзи) have no form contrast to check.
    invariant: bool = False

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> SentenceSet:
        return cls(
            note_id=int(payload["note_id"]),
            word=str(payload["word"]),
            sentences=tuple(Sentence.from_mapping(item) for item in payload["sentences"]),
            lemma=str(payload["lemma"]) if payload.get("lemma") else None,
            pos=str(payload["pos"]) if payload.get("pos") else None,
            invariant=bool(payload.get("invariant", False)),
        )

    @property
    def slots(self) -> tuple[int, ...]:
        return tuple(sentence.slot for sentence in self.sentences)


@dataclass(frozen=True)
class Finding:
    note_id: int
    word: str
    message: str

    def __str__(self) -> str:
        return f"{self.word} ({self.note_id}): {self.message}"


def load_sentence_sets(dir_path: Path) -> list[SentenceSet]:
    """Every set in every ``*.json`` under ``dir_path``, sorted by filename."""
    return load_sets(dir_path, SentenceSet.from_payload)


def free_slots(fields: dict[str, str]) -> list[int]:
    """The example slots that carry no Russian text yet."""
    return [slot for slot in SENTENCE_SLOTS if not fields.get(SLOT_FIELDS[slot].exs, "").strip()]


def field_updates(sentence_set: SentenceSet, fields: dict[str, str]) -> dict[str, str]:
    """The field patch for a set; already-identical slots are left alone."""
    updates: dict[str, str] = {}
    for sentence in sentence_set.sentences:
        spec = SLOT_FIELDS[sentence.slot]
        if fields.get(spec.exs, "").strip() == sentence.ru:
            continue
        updates[spec.exs] = sentence.ru
        updates[spec.tra] = sentence.en
        updates[spec.length] = str(len(sentence.ru))
    return updates


def _has_cyrillic(text: str) -> bool:
    return any(char in CYRILLIC for char in text.lower())


def _target_reading(sentence: str, target_lemma: str) -> tuple[int, Word, list[Word]] | None:
    """The token reading that matches the target lemma, best reading first.

    Falls back to every parse of the token so a homograph (``душ`` shower vs
    the genitive plural of ``душа``) can resolve to the deck's sense.
    """
    tokens = read_tokens(sentence)
    for index, token in enumerate(tokens):
        if token.normalized == target_lemma:
            return index, token, tokens
    for index, token in enumerate(tokens):
        for reading in readings(token.text):
            if reading.normalized == target_lemma:
                return index, reading, tokens
    return None


def _agreement_gender(tokens: list[Word], index: int, number: str | None, case: str | None) -> str | None:
    """Gender of the token that actually agrees with the noun at ``index``.

    A modifier (adjective/participle) agrees when adjacent; a past-tense verb
    only counts as the subject's agreement when it directly follows a
    nominative noun. Anything looser picks up an unrelated verb two words
    away and makes the gender check meaningless.
    """
    target_case = case or "nomn"
    best: tuple[int, str | None] | None = None
    for offset, token in enumerate(tokens):
        if _is_gender_token(token, index, offset, number):
            continue
        distance = abs(offset - index)
        modifier = token.pos in {"ADJF", "PRTF"} and distance <= 2
        subject_verb = token.pos == "VERB" and token.tense == "past" and target_case == "nomn" and distance == 1
        if not (modifier or subject_verb):
            continue
        if best is None or distance < best[0]:
            best = (distance, token.gender)
    return best[1] if best else None


def _form_signature(sentence: str, target_lemma: str, target_pos: str | None) -> tuple[str | None, ...] | None:
    found = _target_reading(sentence, target_lemma)
    if found is None:
        return None
    index, token, tokens = found
    if target_pos in {"ADJF", "ADJS"}:
        return (token.pos, token.gender, token.number, token.case)
    if target_pos == "NOUN":
        agreement = _agreement_gender(tokens, index, token.number, token.case)
        return (token.pos, token.number, token.case, agreement)
    return (token.pos, token.gender, token.number, token.case, token.tense, token.person)


def _is_gender_token(token: Any, index: int, offset: int, number: str | None) -> bool:
    """A token that cannot be the gender-agreeing neighbour."""
    return offset == index or not token.gender or bool(token.number and number and token.number != number)


def _needs_gender_check(target_pos: str | None, plural_only: bool, sentence_set: SentenceSet) -> bool:
    """The target is a gendered nominal that the check can judge."""
    return target_pos in {"NOUN", "ADJF", "ADJS"} and not plural_only and not sentence_set.invariant


def _needs_form_check(sentence_set: SentenceSet, effective_pos: str | None, target_forms: Sequence[Any]) -> bool:
    """A contrasting form check applies to this set."""
    return not sentence_set.invariant and effective_pos not in INVARIANT_POS and len(target_forms) > 1


def _gender_findings(
    sentence_set: SentenceSet,
    fields: dict[str, str],
    target_pos: str | None,
    target_lemma: str,
    *,
    plural_only: bool = False,
) -> list[Finding]:
    if not _needs_gender_check(target_pos, plural_only, sentence_set):
        return []
    genders: set[str | None] = set()
    adjective_shapes: set[tuple[str | None, str | None]] = set()
    for sentence in sentence_set.sentences:
        found = _target_reading(sentence.ru, target_lemma)
        if found is None:
            continue
        index, token, tokens = found
        if target_pos in {"ADJF", "ADJS"}:
            adjective_shapes.add((token.gender, token.number))
        else:
            genders.add(_agreement_gender(tokens, index, token.number, token.case))
    if target_pos in {"ADJF", "ADJS"}:
        # The adjective itself carries gender/number: plural is a distinct
        # shape, which is what noun-like adjectives (прохожий) rely on.
        if len(adjective_shapes) < 2:
            return [Finding(sentence_set.note_id, sentence_set.word, "adjective forms do not contrast gender/number")]
        return []
    tag = fields.get("Tag", "").strip()
    if tag in COMMON_GENDER_TAGS:
        if not {"masc", "femn"}.issubset(genders):
            return [
                Finding(
                    sentence_set.note_id,
                    sentence_set.word,
                    "common-gender noun needs both masculine and feminine agreement",
                )
            ]
        return []
    declared = GENDER_TAGS.get(tag)
    if declared is None:
        if not any(genders):
            return [
                Finding(sentence_set.note_id, sentence_set.word, "no adjective or past verb marks the noun's gender")
            ]
        return []
    if declared not in genders:
        return [Finding(sentence_set.note_id, sentence_set.word, f"no {declared} agreement marks the noun's gender")]
    return []


# lucidlint: ignore complexity the ordered checks are the published sentence gate
def validate(
    sentence_set: SentenceSet,
    fields: dict[str, str],
    *,
    max_chars: int = MAX_CHARS,
    max_words: int = MAX_WORDS,
) -> list[Finding]:
    """Every rule the authored set must satisfy before it may be written."""
    findings: list[Finding] = []
    note_id, word = sentence_set.note_id, sentence_set.word
    tag = fields.get("Tag", "").strip()
    target_lemma = sentence_set.lemma or lemma(word)
    target_forms = [form for form in paradigm(sentence_set.lemma or word, tag_pos_family(tag)) if form.pos is not None]
    target_pos = sentence_set.pos or (target_forms[0].pos if target_forms else None)
    # The deck's Tag says what the word is used as: сборная/вселенная are
    # tagged nf but pymorphy sees the adjective they came from. Validate them
    # as nouns so gender agreement is checked against the right paradigm.
    if tag in NOUN_TAGS:
        effective_pos = "NOUN"
    elif tag in ADJECTIVE_TAGS:
        effective_pos = "ADJF"
    else:
        effective_pos = target_pos
    word_reading = read_tokens(word)
    plural_only = bool(word_reading) and word_reading[0].number == "plur"

    if not sentence_set.sentences:
        return [Finding(note_id, word, "no sentences")]
    if len(set(sentence_set.slots)) != len(sentence_set.slots):
        findings.append(Finding(note_id, word, "duplicate slot in set"))
    if any(slot not in SENTENCE_SLOTS for slot in sentence_set.slots):
        findings.append(Finding(note_id, word, f"slot outside {SENTENCE_SLOTS}"))

    own_slots = set(sentence_set.slots)
    other_ru = {fields.get(SLOT_FIELDS[slot].exs, "").strip() for slot in SENTENCE_SLOTS if slot not in own_slots}
    other_ru.add(fields.get("First Exs", "").strip())
    other_en = {fields.get(SLOT_FIELDS[slot].tra, "").strip() for slot in SENTENCE_SLOTS if slot not in own_slots}
    other_en.add(fields.get("First Tra", "").strip())
    seen_ru: set[str] = set()
    seen_en: set[str] = set()
    signatures: set[tuple[str | None, ...]] = set()

    for sentence in sentence_set.sentences:
        if not sentence.ru or not sentence.en:
            findings.append(Finding(note_id, word, f"slot {sentence.slot}: empty side"))
            continue
        if _has_cyrillic(sentence.en):
            findings.append(Finding(note_id, word, f"slot {sentence.slot}: English side has Cyrillic"))
        if len(sentence.ru) > max_chars:
            findings.append(Finding(note_id, word, f"slot {sentence.slot}: {len(sentence.ru)} chars > {max_chars}"))
        if len(sentence.ru.split()) > max_words:
            findings.append(
                Finding(note_id, word, f"slot {sentence.slot}: {len(sentence.ru.split())} words > {max_words}")
            )
        if sentence.ru in seen_ru or sentence.ru in other_ru:
            findings.append(Finding(note_id, word, f"slot {sentence.slot}: duplicate Russian sentence"))
        if sentence.en in seen_en or sentence.en in other_en:
            findings.append(Finding(note_id, word, f"slot {sentence.slot}: duplicate English translation"))
        seen_ru.add(sentence.ru)
        seen_en.add(sentence.en)

        existing = fields.get(SLOT_FIELDS[sentence.slot].exs, "").strip()
        if existing and existing != sentence.ru:
            findings.append(Finding(note_id, word, f"slot {sentence.slot}: already filled with different text"))
        if _target_reading(sentence.ru, target_lemma) is None:
            findings.append(Finding(note_id, word, f"slot {sentence.slot}: no form of '{word}'"))
            continue
        signature = _form_signature(sentence.ru, target_lemma, effective_pos)
        if signature:
            signatures.add(signature)

    if _needs_form_check(sentence_set, effective_pos, target_forms) and len(signatures) < min(
        MAX_DISTINCT_FORMS, len(sentence_set.sentences)
    ):
        findings.append(Finding(note_id, word, f"only {len(signatures)} distinct forms of '{word}' across the set"))
    findings.extend(_gender_findings(sentence_set, fields, effective_pos, target_lemma, plural_only=plural_only))
    return findings


def validate_all(sets: list[SentenceSet], fields_by_note: dict[int, dict[str, str]]) -> list[Finding]:
    """Validate a batch; a note missing from ``fields_by_note`` is a finding."""
    findings: list[Finding] = []
    for sentence_set in sets:
        fields = fields_by_note.get(sentence_set.note_id)
        if fields is None:
            findings.append(Finding(sentence_set.note_id, sentence_set.word, "note not found"))
            continue
        findings.extend(validate(sentence_set, fields))
    return findings
