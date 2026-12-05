"""Markdown report rendering for a deck audit run."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from anki_deck_audit.coverage import DeckCoverage
from anki_deck_audit.performance import (
    CardPerf,
    DeckPerf,
    combo_performance,
    note_text,
)
from anki_deck_audit.pull import DeckSnapshot

TOP_UNPARSED = 8

TOP_WEAK_CARDS = 8
TOP_STRUGGLING_COMBOS = 10
MIN_REVIEWS_FOR_LISTING = 4
MIN_REVIEWS_FOR_COMBO = 3


def _table_header(title: str, columns: list[str]) -> list[str]:
    """The title, blank line, header row and delimiter row of a markdown table."""
    header = " | ".join(columns)
    delimiter = "|" + "---|" * len(columns)
    return [f"### {title}", "", f"| {header} |", delimiter]


@dataclass(frozen=True)
class DeckReport:
    """Everything the rendering needs for one deck."""

    snapshot: DeckSnapshot
    coverage: DeckCoverage
    perf: DeckPerf
    card_perfs: dict[int, CardPerf]
    metrics: dict[str, float]


def _md_escape(text: str) -> str:
    return text.replace("|", "\\|").replace("→", "->")


def _coverage_rows(coverage: DeckCoverage) -> Iterable[str]:
    for axis in sorted(coverage.axes):
        counter: Counter[str] = coverage.axes[axis]
        rows = "\n".join(f"| {_md_escape(combo)} | {count} |" for combo, count in counter.most_common())
        yield f"**{axis}**\n\n| combo | notes |\n|---|---|\n{rows}"


# lucidlint: ignore complexity the section order and thresholds are the report UX contract
def _deck_section(deck: str, report: DeckReport) -> Iterable[str]:
    snapshot = report.snapshot
    coverage = report.coverage
    perf = report.perf
    yield f"## `{deck}`"
    yield ""
    yield (
        f"Profile: **{coverage.profile or 'none'}** — {len(snapshot.notes)} notes, "
        f"{len(snapshot.cards)} cards, {perf.reviewed_cards} reviewed, "
        f"{perf.total_agains}/{perf.total_reviews} Again ({perf.overall_again_rate:.0%}), "
        f"{perf.leech_cards} leech cards."
    )
    yield ""

    if coverage.duplicates:
        yield f"**{len(coverage.duplicates)} duplicated Russian texts** (same Back, multiple notes):"
        for text, ids in list(coverage.duplicates.items())[:5]:
            yield f"- `{_md_escape(text[:70])}` — notes {ids}"
        yield ""

    if not coverage.axes:
        yield "No profile matches this deck — no axis analysis."
        yield ""
        return

    yield "### Coverage by axis"
    yield ""
    yield from _coverage_rows(coverage)
    yield ""

    if coverage.missing:
        yield "**Missing combinations** (expected but absent):"
        for axis, combos in coverage.missing.items():
            yield f"- {axis}: {', '.join(combos)}"
        yield ""
    if coverage.thin_combos:
        yield "**Thin combinations** (exactly one source note):"
        for axis, combos in coverage.thin_combos.items():
            listed = ", ".join(combos[:12])
            yield f"- {axis}: {listed}{' …' if len(combos) > 12 else ''}"
        yield ""

    unparsed = coverage.axes.get("unparsed", Counter())
    if unparsed:
        top = ", ".join(f"{token}({count})" for token, count in unparsed.most_common(TOP_UNPARSED))
        yield f"Tokens pymorphy3 could not parse: {top}"
        yield ""

    weak = sorted(
        (entry for entry in report.card_perfs.values() if entry.reviews >= MIN_REVIEWS_FOR_LISTING),
        key=lambda entry: (-entry.again_rate, -entry.reviews),
    )[:TOP_WEAK_CARDS]
    if weak:
        yield from _table_header(
            "Weakest reviewed cards (≥4 reviews, by Again-rate)",
            ["again%", "reviews", "lapses", "interval", "note"],
        )
        for entry in weak:
            note = snapshot.note_index.get(entry.note_id)
            text = note_text(note) if note else f"note {entry.note_id}"
            yield (
                f"| {entry.again_rate:.0%} | {entry.reviews} | {entry.card_lapses} | "
                f"{entry.interval_days}d | {_md_escape(text)} |"
            )
        yield ""

    combos = [
        combo
        for combo in combo_performance(snapshot, report.card_perfs, coverage)
        if combo.reviews >= MIN_REVIEWS_FOR_COMBO
    ][:TOP_STRUGGLING_COMBOS]
    if combos:
        yield from _table_header(
            "Combinations with the worst review outcomes (≥3 reviews)",
            ["axis", "combo", "notes", "reviews", "again%", "leech cards"],
        )
        for combo in combos:
            yield (
                f"| {_md_escape(combo.axis)} | {_md_escape(combo.combo)} | {combo.notes} | "
                f"{combo.reviews} | {combo.again_rate:.0%} | {combo.leeches} |"
            )
        yield ""


def render_report(
    *,
    scope_roots: list[str],
    decks: list[str],
    by_deck: dict[str, DeckReport],
    generated_on: date,
    source: str,
) -> str:
    """Render the full audit report for the given decks, in order."""
    lines: list[str] = [
        "# Anki deck audit",
        "",
        f"- Generated: {generated_on.isoformat()}",
        f"- Data: {source}",
        f"- Scope: {', '.join(scope_roots)}",
        "- Method: pymorphy3 morphological tagging of the Russian side; Again-rate from the raw "
        "review log (scheduler-independent); AnkiConnect exposes no FSRS stability/difficulty.",
        "",
        "## Summary",
        "",
        "| deck | profile | notes | cards | reviewed | reviews | again% | median again% | "
        "weak share% | leeches | gaps | 1-note combos |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for deck in decks:
        report = by_deck[deck]
        coverage = report.coverage
        gaps = sum(len(v) for v in coverage.missing.values())
        thin = sum(len(v) for v in coverage.thin_combos.values())
        short = deck.replace("_Русский Язык::", "…").replace("Грамматика::", "")
        lines.append(
            f"| {short} | {coverage.profile or '—'} | {len(report.snapshot.notes)} | {report.perf.cards} | "
            f"{report.perf.reviewed_cards} | {report.perf.total_reviews} | {report.perf.overall_again_rate:.0%} | "
            f"{report.metrics['median_again_rate']:.0%} | {report.metrics['weak_card_share']:.0%} | "
            f"{report.perf.leech_cards} | {gaps} | {thin} |"
        )
    lines.append("")
    for deck in decks:
        lines.extend(_deck_section(deck, by_deck[deck]))
    return "\n".join(lines)
