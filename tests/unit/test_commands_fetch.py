"""Corpus downloads write their tables and reuse cached files."""

from __future__ import annotations

from pathlib import Path

from pyfakefs.fake_filesystem import FakeFilesystem

from anki_deck_audit.commands.fetch import Datasets, fetch


class Response:
    def __enter__(self) -> Response:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def read(self) -> bytes:
        return b"table"


def opener(calls: list[tuple[str, int]]):
    def open_url(url: str, timeout: int) -> Response:
        calls.append((url, timeout))
        return Response()

    return open_url


def test_fetch_dictionary_downloads_then_reuses(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    calls: list[tuple[str, int]] = []
    first = fetch(tmp_path, Datasets.DICTIONARY, opener=opener(calls))
    assert len(first) == 4
    second = fetch(tmp_path, Datasets.DICTIONARY, opener=opener(calls))
    assert len(second) == 4
    assert len(calls) == 4


def test_fetch_tatoeba_downloads_then_reuses(fs: FakeFilesystem) -> None:
    tmp_path = Path("/work")
    fs.create_dir(tmp_path)
    calls: list[tuple[str, int]] = []
    first = fetch(tmp_path, Datasets.TATOEBA, opener=opener(calls))
    assert len(first) == 3
    second = fetch(tmp_path, Datasets.TATOEBA, opener=opener(calls))
    assert len(second) == 3
    assert len(calls) == 3
