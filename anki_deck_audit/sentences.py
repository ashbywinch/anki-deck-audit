"""Remedial sentence sets for weak vocabulary notes.

A set fills the empty example slots of one ``Russian Vocabulary`` note. The
model already renders those slots as listening/speaking cards, so the only
authored data is Russian sentence + English translation per slot. This module
is the model, the loader, and the *pure* quality gate: it never talks to
Anki. Applying a set is :mod:`anki_deck_audit.remedy`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple, TypedDict

from anki_deck_audit.morphology import Morphology
from anki_deck_audit.shared.batch import Batch


@dataclass(frozen=True)
class Sentences:
    """The sentence-set model, loader, and pure quality gate."""

    lang: str = "ru"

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
    ALL_EXAMPLES = ("First Exs", "Second Exs", "Third Exs", "Fourth Exs")
    ALL_TRANSLATIONS = ("First Tra", "Second Tra", "Third Tra", "Fourth Tra")

    @dataclass(frozen=True)
    class SlotFields:
        """The four model fields one sentence slot owns."""

        exs: str
        tra: str
        audio: str
        length: str

    @dataclass(frozen=True)
    class Sentence:
        slot: int
        ru: str
        en: str

        @classmethod
        def from_mapping(cls, item: Any) -> Sentences.Sentence:
            """One authored sentence from its JSON object."""
            return cls(
                slot=int(item["slot"]),
                ru=str(item["ru"]).strip(),
                en=str(item["en"]).strip(),
            )

    class Payload(TypedDict):
        note_id: int
        word: str
        sentences: list[Any]
        lemma: str
        pos: str
        invariant: bool

    @dataclass(frozen=True)
    class Finding:
        note_id: int
        word: str
        message: str

        def __str__(self) -> str:
            return f"{self.word} ({self.note_id}): {self.message}"

    class Findings(list["Sentences.Finding"]):
        """The quality-gate findings."""

    @dataclass(frozen=True)
    class Contract:
        """The target-form contract one set is validated against."""

        word: str
        note_id: int
        target_lemma: str
        target_forms: list[Any]
        effective_pos: str | None
        target_pos: str | None
        plural_only: bool

    class TargetReading(NamedTuple):
        index: int
        token: Morphology.Word
        tokens: list[Morphology.Word]

    @dataclass
    class AuditContext:
        """The per-set state the sentence loop threads through."""

        word: str
        note_id: int
        target_lemma: str
        effective_pos: str | None
        other_ru: set[str]
        other_en: set[str]
        fields: dict[str, str]
        max_chars: int
        max_words: int
        seen_ru: set[str] = field(default_factory=set)
        seen_en: set[str] = field(default_factory=set)
        signatures: set[tuple[str | None, ...]] = field(default_factory=set)

    @dataclass(frozen=True)
    class SentenceSet:
        note_id: int
        word: str
        sentences: tuple[Sentences.Sentence, ...]
        # Homograph overrides: душ (shower) vs душа (soul), всего (particle)
        # vs весь. Set only when the best parse is the wrong word.
        lemma: str | None = None
        pos: str | None = None
        # Indeclinable nouns (жалюзи) have no form contrast to check.
        invariant: bool = False

        @classmethod
        def from_payload(cls, payload: Sentences.Payload) -> Sentences.SentenceSet:
            return cls(
                note_id=int(payload["note_id"]),
                word=str(payload["word"]),
                sentences=tuple(Sentences.Sentence.from_mapping(item) for item in payload["sentences"]),
                lemma=str(payload["lemma"]) if payload.get("lemma") else None,
                pos=str(payload["pos"]) if payload.get("pos") else None,
                invariant=bool(payload.get("invariant", False)),
            )

        @property
        def slots(self) -> tuple[int, ...]:
            return tuple(sentence.slot for sentence in self.sentences)

        def field_updates(self, fields: dict[str, str]) -> dict[str, str]:
            """The field patch for a set; already-identical slots are left alone."""
            updates: dict[str, str] = {}
            for sentence in self.sentences:
                spec = Sentences.SLOT_FIELDS[sentence.slot]
                if fields.get(spec.exs, "").strip() == sentence.ru:
                    continue
                updates[spec.exs] = sentence.ru
                updates[spec.tra] = sentence.en
                updates[spec.length] = str(len(sentence.ru))
            return updates

        def validate(
            self,
            fields: dict[str, str],
            *,
            max_chars: int | None = None,
            max_words: int | None = None,
        ) -> Sentences.Findings:
            """Every rule the authored set must satisfy before it may be written."""
            max_chars = Sentences.MAX_CHARS if max_chars is None else max_chars
            max_words = Sentences.MAX_WORDS if max_words is None else max_words
            contract = self._contract(fields)
            findings = Sentences.Findings()
            if not self.sentences:
                findings.append(Sentences.Finding(contract.note_id, contract.word, "no sentences"))
                return findings
            if len(set(self.slots)) != len(self.slots):
                findings.append(Sentences.Finding(contract.note_id, contract.word, "duplicate slot in set"))
            if any(slot not in Sentences.SENTENCE_SLOTS for slot in self.slots):
                findings.append(
                    Sentences.Finding(
                        contract.note_id,
                        contract.word,
                        f"slot outside {Sentences.SENTENCE_SLOTS}",
                    )
                )
            context = self._audit_context(fields, contract, max_chars, max_words)
            for sentence in self.sentences:
                findings.extend(self._sentence_findings(sentence, context))
            if Sentences._needs_form_check(self, contract.effective_pos, contract.target_forms) and len(
                context.signatures
            ) < min(Sentences.MAX_DISTINCT_FORMS, len(self.sentences)):
                findings.append(
                    Sentences.Finding(
                        contract.note_id,
                        contract.word,
                        f"only {len(context.signatures)} distinct forms of '{contract.word}' across the set",
                    )
                )
            findings.extend(
                self._gender_findings(
                    fields,
                    contract.effective_pos,
                    contract.target_lemma,
                    plural_only=contract.plural_only,
                )
            )
            return findings

        def _contract(self, fields: dict[str, str]) -> Sentences.Contract:
            tag = fields.get("Tag", "").strip()
            target_lemma = self.lemma or Morphology.lemma(self.word)
            target_forms = [
                form
                for form in Morphology.paradigm(self.lemma or self.word, Sentences.tag_pos_family(tag))
                if form.pos is not None
            ]
            target_pos = self.pos or (target_forms[0].pos if target_forms else None)
            # The deck's Tag says what the word is used as: сборная/вселенная
            # are tagged nf but pymorphy sees the adjective they came from.
            if tag in Sentences.NOUN_TAGS:
                effective_pos = "NOUN"
            elif tag in Sentences.ADJECTIVE_TAGS:
                effective_pos = "ADJF"
            else:
                effective_pos = target_pos
            word_reading = Morphology.read_tokens(self.word)
            plural_only = bool(word_reading) and word_reading[0].number == "plur"
            return Sentences.Contract(
                word=self.word,
                note_id=self.note_id,
                target_lemma=target_lemma,
                target_forms=target_forms,
                effective_pos=effective_pos,
                target_pos=target_pos,
                plural_only=plural_only,
            )

        def _audit_context(
            self,
            fields: dict[str, str],
            contract: Sentences.Contract,
            max_chars: int,
            max_words: int,
        ) -> Sentences.AuditContext:
            own_slots = set(self.slots)
            other_ru = {
                fields.get(Sentences.SLOT_FIELDS[slot].exs, "").strip()
                for slot in Sentences.SENTENCE_SLOTS
                if slot not in own_slots
            }
            other_ru.add(fields.get("First Exs", "").strip())
            other_en = {
                fields.get(Sentences.SLOT_FIELDS[slot].tra, "").strip()
                for slot in Sentences.SENTENCE_SLOTS
                if slot not in own_slots
            }
            other_en.add(fields.get("First Tra", "").strip())
            return Sentences.AuditContext(
                word=contract.word,
                note_id=contract.note_id,
                target_lemma=contract.target_lemma,
                effective_pos=contract.effective_pos,
                other_ru=other_ru,
                other_en=other_en,
                fields=fields,
                max_chars=max_chars,
                max_words=max_words,
            )

        @staticmethod
        def _sentence_findings(sentence: Sentences.Sentence, context: Sentences.AuditContext) -> Sentences.Findings:
            findings = Sentences.Findings()
            if not sentence.ru or not sentence.en:
                findings.append(
                    Sentences.Finding(
                        context.note_id,
                        context.word,
                        f"slot {sentence.slot}: empty side",
                    )
                )
                return findings
            if Sentences._has_cyrillic(sentence.en):
                findings.append(
                    Sentences.Finding(
                        context.note_id,
                        context.word,
                        f"slot {sentence.slot}: English side has Cyrillic",
                    )
                )
            if len(sentence.ru) > context.max_chars:
                findings.append(
                    Sentences.Finding(
                        context.note_id,
                        context.word,
                        f"slot {sentence.slot}: {len(sentence.ru)} chars > {context.max_chars}",
                    )
                )
            if len(sentence.ru.split()) > context.max_words:
                findings.append(
                    Sentences.Finding(
                        context.note_id,
                        context.word,
                        f"slot {sentence.slot}: {len(sentence.ru.split())} words > {context.max_words}",
                    )
                )
            if sentence.ru in context.seen_ru or sentence.ru in context.other_ru:
                findings.append(
                    Sentences.Finding(
                        context.note_id,
                        context.word,
                        f"slot {sentence.slot}: duplicate Russian sentence",
                    )
                )
            if sentence.en in context.seen_en or sentence.en in context.other_en:
                findings.append(
                    Sentences.Finding(
                        context.note_id,
                        context.word,
                        f"slot {sentence.slot}: duplicate English translation",
                    )
                )
            context.seen_ru.add(sentence.ru)
            context.seen_en.add(sentence.en)
            existing = context.fields.get(Sentences.SLOT_FIELDS[sentence.slot].exs, "").strip()
            if existing and existing != sentence.ru:
                findings.append(
                    Sentences.Finding(
                        context.note_id,
                        context.word,
                        f"slot {sentence.slot}: already filled with different text",
                    )
                )
            if Sentences._target_reading(sentence.ru, context.target_lemma) is None:
                findings.append(
                    Sentences.Finding(
                        context.note_id,
                        context.word,
                        f"slot {sentence.slot}: no form of '{context.word}'",
                    )
                )
                return findings
            signature = Sentences._form_signature(sentence.ru, context.target_lemma, context.effective_pos)
            if signature:
                context.signatures.add(signature)
            return findings

        def _gender_findings(
            self,
            fields: dict[str, str],
            target_pos: str | None,
            target_lemma: str,
            *,
            plural_only: bool = False,
        ) -> Sentences.Findings:
            findings = Sentences.Findings()
            if not Sentences._needs_gender_check(target_pos, plural_only, self):
                return findings
            genders: set[str | None] = set()
            adjective_shapes: set[tuple[str | None, str | None]] = set()
            for sentence in self.sentences:
                found = Sentences._target_reading(sentence.ru, target_lemma)
                if found is None:
                    continue
                index, token, tokens = found.index, found.token, found.tokens
                if target_pos in {"ADJF", "ADJS"}:
                    adjective_shapes.add((token.gender, token.number))
                else:
                    genders.add(Sentences._agreement_gender(tokens, index, token.number, token.case))
            if target_pos in {"ADJF", "ADJS"}:
                if len(adjective_shapes) < 2:
                    findings.append(
                        Sentences.Finding(
                            self.note_id,
                            self.word,
                            "adjective forms do not contrast gender/number",
                        )
                    )
                return findings
            tag = fields.get("Tag", "").strip()
            if tag in Sentences.COMMON_GENDER_TAGS:
                if not {"masc", "femn"}.issubset(genders):
                    findings.append(
                        Sentences.Finding(
                            self.note_id,
                            self.word,
                            "common-gender noun needs both masculine and feminine agreement",
                        )
                    )
                return findings
            declared = Sentences.GENDER_TAGS.get(tag)
            if declared is None:
                if not any(genders):
                    findings.append(
                        Sentences.Finding(
                            self.note_id,
                            self.word,
                            "no adjective or past verb marks the noun's gender",
                        )
                    )
                return findings
            if declared not in genders:
                findings.append(
                    Sentences.Finding(
                        self.note_id,
                        self.word,
                        f"no {declared} agreement marks the noun's gender",
                    )
                )
            return findings

    class Sets(list["Sentences.SentenceSet"]):
        """A batch of sentence sets."""

    SLOT_FIELDS = {
        2: SlotFields(exs="Second Exs", tra="Second Tra", audio="2nd Audio", length="Length 2"),
        3: SlotFields(exs="Third Exs", tra="Third Tra", audio="3rd Audio", length="Length 3"),
        4: SlotFields(exs="Fourth Exs", tra="Fourth Tra", audio="4th Audio", length="Length 4"),
    }

    @classmethod
    def tag_pos_family(cls, tag: str) -> frozenset[str] | None:
        """The pymorphy3 POS family a deck tag describes, or ``None`` if unknown."""
        tag = tag.strip()
        if tag in cls.NOUN_TAGS:
            return frozenset({"NOUN"})
        if tag in cls.ADJECTIVE_TAGS:
            return frozenset({"ADJF", "ADJS"})
        if tag in cls.VERB_TAGS:
            return frozenset({"INFN", "VERB"})
        return None

    @classmethod
    def load(cls, dir_path: Path) -> Sets:
        """Every set in every ``*.json`` under ``dir_path``, sorted by filename."""
        return cls.Sets(Batch.load_sets(dir_path, cls.SentenceSet.from_payload))

    @classmethod
    def free_slots(cls, fields: dict[str, str]) -> list[int]:
        """The example slots that carry no Russian text yet."""
        return [slot for slot in cls.SENTENCE_SLOTS if not fields.get(cls.SLOT_FIELDS[slot].exs, "").strip()]

    @classmethod
    def validate_all(cls, sets: list[Sentences.SentenceSet], fields_by_note: dict[int, dict[str, str]]) -> Findings:
        """Validate a batch; a note missing from ``fields_by_note`` is a finding."""
        findings = cls.Findings()
        for sentence_set in sets:
            fields = fields_by_note.get(sentence_set.note_id)
            if fields is None:
                findings.append(cls.Finding(sentence_set.note_id, sentence_set.word, "note not found"))
                continue
            findings.extend(sentence_set.validate(fields))
        return findings

    @staticmethod
    def _has_cyrillic(text: str) -> bool:
        return any(char in Sentences.CYRILLIC for char in text.lower())

    @staticmethod
    def _target_reading(sentence: str, target_lemma: str) -> TargetReading | None:
        """The token reading that matches the target lemma, best reading first.

        Falls back to every parse of the token so a homograph (``душ`` shower
        vs the genitive plural of ``душа``) can resolve to the deck's sense.
        """
        tokens = Morphology.read_tokens(sentence)
        for index, token in enumerate(tokens):
            if token.normalized == target_lemma:
                return Sentences.TargetReading(index=index, token=token, tokens=tokens)
        for index, token in enumerate(tokens):
            for reading in Morphology.readings(token.text):
                if reading.normalized == target_lemma:
                    return Sentences.TargetReading(index=index, token=reading, tokens=tokens)
        return None

    @staticmethod
    def _agreement_gender(
        tokens: list[Morphology.Word],
        index: int,
        number: str | None,
        case: str | None,
    ) -> str | None:
        """Gender of the token that actually agrees with the noun at ``index``."""
        target_case = case or "nomn"
        best: tuple[int, str | None] | None = None
        for offset, token in enumerate(tokens):
            if Sentences._is_gender_token(token, index, offset, number):
                continue
            distance = abs(offset - index)
            modifier = token.pos in {"ADJF", "PRTF"} and distance <= 2
            subject_verb = token.pos == "VERB" and token.tense == "past" and target_case == "nomn" and distance == 1
            if not (modifier or subject_verb):
                continue
            if best is None or distance < best[0]:
                best = (distance, token.gender)
        return best[1] if best else None

    @staticmethod
    def _form_signature(sentence: str, target_lemma: str, target_pos: str | None) -> tuple[str | None, ...] | None:
        found = Sentences._target_reading(sentence, target_lemma)
        if found is None:
            return None
        index, token, tokens = found.index, found.token, found.tokens
        if target_pos in {"ADJF", "ADJS"}:
            return (token.pos, token.gender, token.number, token.case)
        if target_pos == "NOUN":
            agreement = Sentences._agreement_gender(tokens, index, token.number, token.case)
            return (token.pos, token.number, token.case, agreement)
        return (
            token.pos,
            token.gender,
            token.number,
            token.case,
            token.tense,
            token.person,
        )

    @staticmethod
    def _is_gender_token(token: Any, index: int, offset: int, number: str | None) -> bool:
        """A token that cannot be the gender-agreeing neighbour."""
        return offset == index or not token.gender or bool(token.number and number and token.number != number)

    @staticmethod
    def _needs_gender_check(target_pos: str | None, plural_only: bool, sentence_set: SentenceSet) -> bool:
        """The target is a gendered nominal that the check can judge."""
        return target_pos in {"NOUN", "ADJF", "ADJS"} and not plural_only and not sentence_set.invariant

    @staticmethod
    def _needs_form_check(
        sentence_set: SentenceSet,
        effective_pos: str | None,
        target_forms: list[Any],
    ) -> bool:
        """A contrasting form check applies to this set."""
        return not sentence_set.invariant and effective_pos not in Sentences.INVARIANT_POS and len(target_forms) > 1
