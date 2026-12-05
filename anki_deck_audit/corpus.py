"""Tatoeba Russian–English corpus: the example-sentence source.

The corpus is downloaded once into ``data/tatoeba/`` (gitignored).  Selection
prefers short sentences whose other words are already common in the deck and
whose target form is the best reading; the ``это`` demonstrative is never
chosen because it makes a lazy example.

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
from typing import Any, NamedTuple

from anki_deck_audit.morphology import Morphology


class Corpus:
    """A loaded Russian–English sentence pair corpus with a token index."""

    WORD_RE = re.compile(r"[А-Яа-яЁё]+(?:-[А-Яа-яЁё]+)*")
    NAME_GRAMMEMES = frozenset({"Name", "Surn", "Patr", "Geox", "Orgn"})
    CONTENT_POS = frozenset({"NOUN", "VERB", "INFN", "ADJF", "ADJS", "ADVB", "PRTF"})
    # All forms of the demonstrative.  The owner's rule is that an example
    # leaning on this word is a lazy example, so the corpus must not supply one.
    ETO_FORMS = frozenset({"это"})

    class Score(NamedTuple):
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

    class Pair(NamedTuple):
        ru: str
        en: str

    class Sentences(dict[str, "Corpus.Pair"]):
        """Sentence id -> (Russian, English)."""

    class Occurrences(list[str]):
        """The sentence ids one surface occurs in."""

    class Index(dict[str, "Corpus.Occurrences"]):
        """Surface -> occurrence list."""

    class Cache(dict[str, "Corpus.SurfaceInfo"]):
        """Surface -> parse info."""

    @dataclass(frozen=True)
    class Sentence:
        ru: str
        en: str
        score: Any

    def __init__(self, sentences: Sentences, index: Index) -> None:
        self.sentences: Corpus.Sentences = sentences
        self.index: Corpus.Index = index
        self.cache: Corpus.Cache = Corpus.Cache()

    @staticmethod
    def _open(path: Path):
        if path.suffix == ".bz2":
            return bz2.open(path, "rt", encoding="utf-8")
        return path.open(encoding="utf-8")

    @staticmethod
    def _table(dir_path: Path, stem: str) -> Path:
        plain = dir_path / f"{stem}.tsv"
        return plain if plain.exists() else dir_path / f"{stem}.tsv.bz2"

    @classmethod
    def _tokenize(cls, text: str) -> list[str]:
        return [Morphology.strip_stress(token) for token in cls.WORD_RE.findall(text)]

    @classmethod
    def load(cls, dir_path: Path, *, max_chars: int = 48, max_words: int = 9) -> Corpus:
        eng: dict[str, str] = {}
        with cls._open(cls._table(dir_path, "eng_sentences")) as handle:
            for line in handle:
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 3:
                    eng[parts[0]] = parts[2]
        links: dict[str, list[str]] = {}
        with cls._open(cls._table(dir_path, "rus-eng_links")) as handle:
            for line in handle:
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 2:
                    links.setdefault(parts[0], []).append(parts[1])
        sentences = cls.Sentences()
        index = cls.Index()
        with cls._open(cls._table(dir_path, "rus_sentences")) as handle:
            for line in handle:
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 3:
                    continue
                sentence_id, ru = parts[0], parts[2]
                if len(ru) > max_chars or len(ru.split()) > max_words:
                    continue
                tokens = cls._tokenize(ru)
                if cls.ETO_FORMS & {token.lower() for token in tokens}:
                    continue
                en = next((eng[link] for link in links.get(sentence_id, []) if link in eng), None)
                if not en:
                    continue
                sentences[sentence_id] = cls.Pair(ru=ru, en=en)
                for token in {token.lower() for token in tokens}:
                    index.setdefault(token, cls.Occurrences()).append(sentence_id)
        return cls(sentences, index)

    def _info(self, surface: str) -> SurfaceInfo:
        key = surface
        if key not in self.cache:
            parses = Morphology.analyzer().parse(surface)
            if not parses:
                self.cache[key] = Corpus.SurfaceInfo(lemma=surface.lower(), pos="UNKN", is_name=False)
            else:
                best = parses[0]
                named = any(Corpus.NAME_GRAMMEMES & {str(gram) for gram in parse.tag.grammemes} for parse in parses)
                self.cache[key] = Corpus.SurfaceInfo(lemma=best.normal_form, pos=str(best.tag.POS), is_name=named)
        return self.cache[key]

    def candidates(
        self,
        lemma: str,
        forms: Iterable[str],
        common_lemmas: set[str],
        *,
        limit: int = 30,
    ) -> list[Sentence]:
        """Short, natural sentences with no harder content words and no names."""
        form_set = {Morphology.strip_stress(form).lower() for form in forms}
        target_lemma = Morphology.strip_stress(lemma).lower().replace("ё", "е")
        ids: set[str] = set()
        for form in form_set:
            ids.update(self.index.get(form, ()))
        out: list[Corpus.Sentence] = []
        for sentence_id in ids:
            pair = self.sentences[sentence_id]
            ru, en = pair.ru, pair.en
            tokens = self._tokenize(ru)
            if not any(token.lower() in form_set for token in tokens):
                continue
            homograph = 1
            hard = 0
            names = 0
            for token in tokens:
                token_lemma, pos, is_name = self._info(token)
                if is_name:
                    names += 1
                elif pos in self.CONTENT_POS and token_lemma != lemma and token_lemma not in common_lemmas:
                    hard += 1
                if token.lower() in form_set:
                    token_lemma = token_lemma.lower().replace("ё", "е")
                    if token_lemma == target_lemma:
                        homograph = 0
            out.append(
                Corpus.Sentence(
                    ru=ru,
                    en=en,
                    score=Corpus.Score(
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

    @staticmethod
    def select_diverse(
        candidates: list[Sentence],
        forms: Iterable[str],
        count: int = 3,
    ) -> list[Sentence]:
        """Pick candidates with different target surfaces where possible."""
        form_set = {Morphology.strip_stress(form).lower() for form in forms}
        chosen: list[Corpus.Sentence] = []
        seen_surfaces: set[str] = set()
        for candidate in candidates:
            surfaces = {token.lower() for token in Corpus._tokenize(candidate.ru) if token.lower() in form_set}
            if surfaces & seen_surfaces:
                continue
            chosen.append(candidate)
            seen_surfaces.update(surfaces)
            if len(chosen) == count:
                return chosen
        for candidate in candidates:
            if candidate not in chosen:
                chosen.append(candidate)
            if len(chosen) == count:
                break
        return chosen
