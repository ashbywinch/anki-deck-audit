"""Pure helpers behind the example-quality commands."""

from __future__ import annotations

from anki_deck_audit.commands.fix_adjective_collocations import FixAdjectiveCollocations
from anki_deck_audit.commands.improve_sentences import ImproveSentences


def test_adjective_collocation_uses_the_first_example() -> None:
    first = "У нас есть антенный провод."
    assert FixAdjectiveCollocations.collocation(first, "антенный") == ("провод", "masc")
    assert ("nomn", "masc", "sing") in FixAdjectiveCollocations.forms_for("антенный", "ADJF")
    frames = FixAdjectiveCollocations.build(first, "антенный")
    assert frames[0][0] == first
    assert "антенного провода" in frames[1][0]


def test_sentence_helpers() -> None:
    assert ImproveSentences.fallback("струя́", "nf") == "Мне нравится струя."
    assert ImproveSentences.has_eto("Это хороший рай.")
    assert not ImproveSentences.has_eto("Струя воды ударила в лицо.")
