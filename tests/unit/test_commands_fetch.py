"""Corpus downloads write their tables and reuse cached files."""

from __future__ import annotations

from pathlib import Path

from anki_deck_audit.commands import fetch_dictionary, fetch_tatoeba


class Response:
    def __enter__(self) -> Response:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def read(self) -> bytes:
        return b"table"


def test_fetch_dictionary_downloads_then_reuses(tmp_path: Path, monkeypatch) -> None:
    calls: list[str] = []

    def urlopen(url: str, timeout: int) -> Response:
        calls.append(url)
        return Response()

    monkeypatch.setattr(fetch_dictionary.urllib.request, "urlopen", urlopen)
    first = fetch_dictionary.fetch(tmp_path)
    assert len(first) == 4
    second = fetch_dictionary.fetch(tmp_path)
    assert len(second) == 4
    assert len(calls) == 4


def test_fetch_tatoeba_downloads_then_reuses(tmp_path: Path, monkeypatch) -> None:
    calls: list[str] = []

    def urlopen(url: str, timeout: int) -> Response:
        calls.append(url)
        return Response()

    monkeypatch.setattr(fetch_tatoeba.urllib.request, "urlopen", urlopen)
    first = fetch_tatoeba.fetch(tmp_path)
    assert len(first) == 3
    second = fetch_tatoeba.fetch(tmp_path)
    assert len(second) == 3
    assert len(calls) == 3
