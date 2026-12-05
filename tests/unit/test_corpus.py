"""Tatoeba corpus selection — short, common-vocabulary, no ``это``."""

from __future__ import annotations

from pathlib import Path

from conftest import allow_morphology
from pyfakefs.fake_filesystem import FakeFilesystem

from anki_deck_audit.corpus import TatoebaCorpus, select_diverse


def write_corpus(tmp_path: Path) -> None:
    (tmp_path / "rus_sentences.tsv").write_text(
        "\n".join(
            [
                "1\trus\tКуст горит.",
                "2\trus\tЭто хороший куст.",
                "3\trus\tТом нашёл куст.",
                "4\trus\tВ саду растёт куст.",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (tmp_path / "rus-eng_links.tsv").write_text("1\t11\n2\t12\n3\t13\n4\t14\n", encoding="utf-8")
    (tmp_path / "eng_sentences.tsv").write_text(
        "\n".join(
            [
                "11\teng\tThe bush is burning.",
                "12\teng\tThis is a good bush.",
                "13\teng\tTom found a bush.",
                "14\teng\tA bush grows in the garden.",
            ]
        )
        + "\n",
        encoding="utf-8",
    )


def test_corpus_filters_eto_and_ranks_common_vocabulary(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    allow_morphology(fs)
    write_corpus(tmp_path)
    corpus = TatoebaCorpus.load(tmp_path)
    candidates = corpus.candidates("куст", {"куст", "куста", "кусты"}, {"сад", "расти"})
    texts = [candidate.ru for candidate in candidates]
    assert "Это хороший куст." not in texts
    assert texts[0] == "В саду растёт куст."
    assert "Том нашёл куст." in texts


def test_select_diverse_prefers_different_target_surfaces(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    allow_morphology(fs)
    write_corpus(tmp_path)
    corpus = TatoebaCorpus.load(tmp_path)
    candidates = corpus.candidates("куст", {"куст", "куста", "кусты"}, {"сад", "расти"})
    chosen = select_diverse(candidates, {"куст", "куста", "кусты"}, 2)
    assert len(chosen) == 2
    assert len({candidate.ru for candidate in chosen}) == 2


def test_homograph_only_matches_rank_last(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    allow_morphology(fs)
    # «жаль» is the predicative ("a pity"), but it is also the shape of
    # жа́лить's imperative.  A sentence where the target parses best as the
    # lemma must beat a homograph even when it contains a harder word.
    (tmp_path / "rus_sentences.tsv").write_text("1\trus\tЖаль.\n2\trus\tОсы жалят.\n", encoding="utf-8")
    (tmp_path / "rus-eng_links.tsv").write_text("1\t11\n2\t12\n", encoding="utf-8")
    (tmp_path / "eng_sentences.tsv").write_text("11\teng\tThat's a pity.\n12\teng\tWasps sting.\n", encoding="utf-8")
    corpus = TatoebaCorpus.load(tmp_path)
    candidates = corpus.candidates("жалить", {"жаль", "жалят"}, set())
    assert [candidate.ru for candidate in candidates] == ["Осы жалят.", "Жаль."]
