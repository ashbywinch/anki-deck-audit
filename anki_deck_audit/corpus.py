"""Human-written example sentences from the Tatoeba corpus.

Templates produce sentences nobody says; a corpus does not.  This module
loads the Russian–English Tatoeba export, indexes the short Russian
sentences, and returns candidates that:

* contain a form of the target lemma,
* are short enough for a card,
* do **not** contain the lazy ``это`` token,
* contain no other content word outside the caller's common vocabulary.
  Proper names are penalised, not banned: a name is easy to read, but a
  sentence about Tom is less interesting than one without him.

The caller supplies the common-lemma set (the deck's frequency ranks), so
the example never introduces a word harder than the one being learned.

A sentence whose only match is a homograph—the target surface parses best
as a different word (``жаль`` is the predicative, not the imperative of
``жалить``)—ranks after every sentence where the target lemma is the best
reading.  It is still usable when nothing better exists.
"""

from __future__ import annotations

import bz2
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from anki_deck_audit.morph import analyzer, strip_stress

_WORD_RE = re.compile(r"[А-Яа-яЁё]+(?:-[А-Яа-яЁё]+)*")
_NAME_GRAMMEMES = frozenset({"Name", "Surn", "Patr", "Geox", "Orgn"})
_CONTENT_POS = frozenset({"NOUN", "VERB", "INFN", "ADJF", "ADJS", "ADVB", "PRTF"})
# All forms of the demonstrative.  The owner's rule is that an example
# leaning on this word is a lazy example, so the corpus must not supply one.
_ETO_FORMS = frozenset({"это"})


class CorpusScore(NamedTuple):
    """Lower is better: real lemma, then few hard words, names, length."""

    homograph: int
    hard_words: int
    proper_names: int
    chars: int
    tokens: int
    sentence_id: str


class SurfaceInfo(NamedTuple):
    """The normalized lemma, POS and name flag for one surface."""

    lemma: str
    pos: str
    is_name: bool


@dataclass(frozen=True)
class CorpusSentence:
    ru: str
    en: str
    score: CorpusScore


def _open(path: Path):
    if path.suffix == ".bz2":
        return bz2.open(path, "rt", encoding="utf-8")
    return path.open(encoding="utf-8")


def _table(dir_path: Path, stem: str) -> Path:
    plain = dir_path / f"{stem}.tsv"
    return plain if plain.exists() else dir_path / f"{stem}.tsv.bz2"


def _tokenize(text: str) -> list[str]:
    return [strip_stress(token) for token in _WORD_RE.findall(text)]


class TatoebaCorpus:
    """A loaded Russian–English sentence pair corpus with a token index."""

    def __init__(
        self,
        sentences: dict[str, tuple[str, str]],
        index: dict[str, list[str]],
    ) -> None:
        self._sentences: dict[str, tuple[str, str]] = sentences
        self._index: dict[str, list[str]] = index
        self._cache: dict[str, SurfaceInfo] = {}

    @classmethod
    def load(cls, dir_path: Path, *, max_chars: int = 48, max_words: int = 9) -> TatoebaCorpus:
        eng: dict[str, str] = {}
        with _open(_table(dir_path, "eng_sentences")) as handle:
            for line in handle:
                parts = line.rstrip("\n").split("\t")
                if len(parts) == 3:
                    eng[parts[0]] = parts[2]
        links: dict[str, list[str]] = {}
        with _open(_table(dir_path, "rus-eng_links")) as handle:
            for line in handle:
                parts = line.rstrip("\n").split("\t")
                if len(parts) == 2:
                    links.setdefault(parts[0], []).append(parts[1])
        sentences: dict[str, tuple[str, str]] = {}
        index: dict[str, list[str]] = {}
        with _open(_table(dir_path, "rus_sentences")) as handle:
            for line in handle:
                parts = line.rstrip("\n").split("\t")
                if len(parts) != 3:
                    continue
                sentence_id, _language, ru = parts
                if len(ru) > max_chars or len(ru.split()) > max_words:
                    continue
                tokens = _tokenize(ru)
                if _ETO_FORMS & {token.lower() for token in tokens}:
                    continue
                en = next((eng[link] for link in links.get(sentence_id, []) if link in eng), None)
                if not en:
                    continue
                sentences[sentence_id] = (ru, en)
                for token in {token.lower() for token in tokens}:
                    index.setdefault(token, []).append(sentence_id)
        return cls(sentences, index)

    def _info(self, surface: str) -> SurfaceInfo:
        key = surface
        if key not in self._cache:
            parses = analyzer().parse(surface)
            if not parses:
                self._cache[key] = SurfaceInfo(lemma=surface.lower(), pos="UNKN", is_name=False)
            else:
                best = parses[0]
                named = any(_NAME_GRAMMEMES & {str(gram) for gram in parse.tag.grammemes} for parse in parses)
                self._cache[key] = SurfaceInfo(lemma=best.normal_form, pos=str(best.tag.POS), is_name=named)
        return self._cache[key]

    def candidates(
        self,
        lemma: str,
        forms: Iterable[str],
        common_lemmas: set[str],
        *,
        limit: int = 30,
    ) -> list[CorpusSentence]:
        """Short, natural sentences with no harder content words and no names."""
        form_set = {strip_stress(form).lower() for form in forms}
        target_lemma = strip_stress(lemma).lower().replace("ё", "е")
        ids: set[str] = set()
        for form in form_set:
            ids.update(self._index.get(form, ()))
        out: list[CorpusSentence] = []
        for sentence_id in ids:
            ru, en = self._sentences[sentence_id]
            tokens = _tokenize(ru)
            if not any(token.lower() in form_set for token in tokens):
                continue
            homograph = 1
            hard = 0
            names = 0
            for token in tokens:
                token_lemma, pos, is_name = self._info(token)
                if is_name:
                    names += 1
                elif pos in _CONTENT_POS and token_lemma != lemma and token_lemma not in common_lemmas:
                    hard += 1
                if token.lower() in form_set:
                    token_lemma = token_lemma.lower().replace("ё", "е")
                    if token_lemma == target_lemma:
                        homograph = 0
            out.append(
                CorpusSentence(
                    ru=ru,
                    en=en,
                    score=CorpusScore(
                        homograph=homograph,
                        hard_words=hard,
                        proper_names=names,
                        chars=len(ru),
                        tokens=len(tokens),
                        sentence_id=sentence_id,
                    ),
                )
            )
        out.sort(key=lambda sentence: sentence.score)
        return out[:limit]


def select_diverse(
    candidates: list[CorpusSentence],
    forms: Iterable[str],
    count: int = 3,
) -> list[CorpusSentence]:
    """Pick candidates with different target surfaces where possible."""
    form_set = {strip_stress(form).lower() for form in forms}
    chosen: list[CorpusSentence] = []
    seen_forms: set[str] = set()
    for candidate in candidates:
        surfaces = {token.lower() for token in _tokenize(candidate.ru) if token.lower() in form_set}
        if surfaces & seen_forms:
            continue
        chosen.append(candidate)
        seen_forms.update(surfaces)
        if len(chosen) == count:
            return chosen
    for candidate in candidates:
        if candidate not in chosen:
            chosen.append(candidate)
        if len(chosen) == count:
            break
    return chosen
