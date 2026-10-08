"""Proposal constraints — the user's review rules enforced as a test.

Every proposals/<date>/*.json must carry cards that:
- have English on the front, Russian on the back;
- contain no annotation text (parentheses/brackets) and no tags;
- use no feminine past-tense verb forms on the Russian side;
- repeat no noun lemma across the whole batch (common, distinct nouns);
- have non-empty fields.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from anki_deck_audit.morph import analyze
from anki_deck_audit.proposal import Proposal, load_proposals

PROPOSALS = Path(__file__).resolve().parents[2] / "proposals"
FORBIDDEN_MARKERS = ("(", ")", "[", "]")
def _proposal_files() -> Iterable[tuple[Path, Proposal]]:
    dirs = sorted({path.parent for path in PROPOSALS.glob("*/**/*.json")})
    assert dirs, "no proposal JSON files found"
    for dir_path in dirs:
        yield from zip(
            sorted(dir_path.glob("*.json")),
            load_proposals(dir_path),
            strict=True,
        )


CYRILLIC = set("абвгдеёжзийклмнопрстуфхцчшщъыьэюя")


def _has_cyrillic(text: str) -> bool:
    return any(char in CYRILLIC for char in text.lower())


def test_cards_are_nonempty_english_front_russian_back() -> None:
    for path, proposal in _proposal_files():
        for index, card in enumerate(proposal.cards):
            assert card.front.strip(), f"{path.name} card {index}: empty front"
            assert card.back.strip(), f"{path.name} card {index}: empty back"
            assert not _has_cyrillic(card.front), f"{path.name} card {index}: front is not English: {card.front!r}"
            assert _has_cyrillic(card.back), f"{path.name} card {index}: back is not Russian: {card.back!r}"


def test_no_annotations_or_tags() -> None:
    for path, proposal in _proposal_files():
        for index, card in enumerate(proposal.cards):
            for marker in FORBIDDEN_MARKERS:
                assert marker not in card.front and marker not in card.back, (
                    f"{path.name} card {index}: annotation marker {marker!r} in "
                    f"{card.front!r} / {card.back!r}"
                )


def test_no_feminine_past_tense_forms() -> None:
    for path, proposal in _proposal_files():
        for index, card in enumerate(proposal.cards):
            for word in analyze(card.back):
                assert not (word.is_past and word.gender == "femn"), (
                    f"{path.name} card {index}: feminine past form {word.text!r} "
                    f"({word.normalized}) in {card.back!r}"
                )


def test_noun_lemmas_are_unique_across_the_batch() -> None:
    seen: dict[str, list[str]] = {}
    for path, proposal in _proposal_files():
        for index, card in enumerate(proposal.cards):
            for word in analyze(card.back):
                if word.pos == "NOUN" and word.normalized:
                    seen.setdefault(word.normalized, []).append(f"{path.name}:{index}")
    repeats = {lemma: where for lemma, where in seen.items() if len(where) > 1}
    assert not repeats, "repeated noun lemmas:\n" + "\n".join(
        f"  {lemma}: {', '.join(where)}" for lemma, where in sorted(repeats.items())
    )