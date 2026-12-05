"""Pure helpers behind the example-quality commands."""

from __future__ import annotations

from anki_deck_audit.commands.fix_adjective_collocations import build, collocation, forms_for
from anki_deck_audit.commands.improve_sentences import fallback, has_eto


def test_adjective_collocation_uses_the_first_example() -> None:
    first = "У нас есть антенный провод."
    assert collocation(first, "антенный") == ("провод", "masc")
    assert ("nomn", "masc", "sing") in forms_for("антенный", "ADJF")
    frames = build(first, "антенный")
    assert frames[0][0] == first
    assert "антенного провода" in frames[1][0]


def test_sentence_helpers() -> None:
    assert fallback("струя́", "nf") == "Мне нравится струя."
    assert has_eto("Это хороший рай.")
    assert not has_eto("Струя воды ударила в лицо.")
