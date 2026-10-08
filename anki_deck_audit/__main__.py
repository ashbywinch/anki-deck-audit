"""CLI for anki-deck-audit: pull deck snapshots and render audit reports."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

from anki_deck_audit.ankiconnect import AnkiConnect, AnkiConnectError
from anki_deck_audit.coverage import analyze_deck
from anki_deck_audit.importing import (
    backup_decks,
    import_planned,
    missing_decks,
    plan_notes,
)
from anki_deck_audit.performance import (
    card_performance,
    deck_metrics,
    deck_performance,
)
from anki_deck_audit.proposal import load_proposals
from anki_deck_audit.pull import (
    expand_roots,
    load_snapshots,
    pull_decks,
    save_snapshots,
)
from anki_deck_audit.report import DeckReport, render_report

DEFAULT_ROOTS = [
    "_Русский Язык::Грамматика",
    "_Русский Язык::Говорение::Род",
    "_Русский Язык::Говорение::1.7 ChatGPT Grammar",
]
DEFAULT_CACHE = Path("data/cache.json")


def _client(base_url: str | None) -> AnkiConnect:
    return AnkiConnect(base_url) if base_url else AnkiConnect()


def _resolve_decks(client: AnkiConnect, roots: list[str]) -> list[str]:
    """Fail fast with a helpful message when Anki or the roots are wrong."""
    try:
        deck_names = client.deck_names()
    except AnkiConnectError as exc:
        raise SystemExit(f"AnkiConnect error: {exc}\nIs Anki running with the AnkiConnect add-on installed?") from exc
    matched = expand_roots(deck_names, roots)
    if not matched:
        hints = sorted(
            {deck for deck in deck_names if any(root.split("::")[-1].lower() in deck.lower() for root in roots)}
        )[:8]
        raise SystemExit(f"No decks under roots {roots}. Matching deck names: {hints or 'none'}")
    return matched


def _cmd_pull(args: argparse.Namespace) -> int:
    client = _client(args.url)
    decks = _resolve_decks(client, args.roots)
    snapshots = pull_decks(client, decks)
    save_snapshots(snapshots, args.cache)
    for deck in decks:
        print(f"{len(snapshots[deck].notes):5d} notes  {deck}")
    return 0


def _cmd_audit(args: argparse.Namespace) -> int:
    client = _client(args.url)
    decks = _resolve_decks(client, args.roots)

    pulled_fresh = args.refresh or not args.cache.exists()
    if pulled_fresh:
        snapshots = pull_decks(client, decks)
        save_snapshots(snapshots, args.cache)
    else:
        snapshots = load_snapshots(args.cache)
        missing = [deck for deck in decks if deck not in snapshots]
        if missing:
            raise SystemExit(f"cache {args.cache} lacks decks: {missing}; re-run with --refresh")

    by_deck: dict[str, DeckReport] = {}
    for deck in decks:
        snapshot = snapshots[deck]
        perfs = card_performance(snapshot)
        by_deck[deck] = DeckReport(
            snapshot=snapshot,
            coverage=analyze_deck(deck, snapshot.notes),
            perf=deck_performance(snapshot, perfs),
            card_perfs=perfs,
            metrics=deck_metrics(perfs),
        )

    report_path = args.report or Path(f"reports/audit-{datetime.now(UTC).date().isoformat()}.md")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    source = (
        f"fresh pull from AnkiConnect ({args.url or 'http://127.0.0.1:8765'})"
        if pulled_fresh
        else f"cache {args.cache}"
    )
    report_path.write_text(
        render_report(
            scope_roots=args.roots,
            decks=decks,
            by_deck=by_deck,
            generated_on=datetime.now(UTC).date(),
            source=source,
        ),
        encoding="utf-8",
    )
    print(f"Report written: {report_path}")
    for deck in decks:
        report = by_deck[deck]
        gaps = sum(len(v) for v in report.coverage.missing.values())
        thin = sum(len(v) for v in report.coverage.thin_combos.values())
        print(
            f"  {deck.split('::')[-1]:<36} notes={len(report.snapshot.notes):4d} "
            f"again={report.perf.overall_again_rate:4.0%} gaps={gaps} thin={thin}"
        )
    return 0


def _cmd_import_proposal(args: argparse.Namespace) -> int:
    proposals = load_proposals(Path(args.dir))
    client = _client(args.url)
    missing = missing_decks(client, proposals)
    if missing:
        raise SystemExit(f"proposal decks not in Anki: {missing}")
    planned = plan_notes(proposals)
    decks = sorted({note.deck for note in planned})
    print(f"{len(planned)} notes across {len(decks)} decks")
    if args.dry_run:
        for deck in decks:
            count = sum(1 for note in planned if note.deck == deck)
            print(f"  would add {count:3d} -> {deck}")
        print("Dry run — nothing written.")
        return 0
    backups: list[Path] = []
    if not args.skip_backup:
        backups = backup_decks(client, decks, args.backup_dir)
    results = import_planned(client, planned)
    for result in results:
        print(f"  added {result.added:3d} -> {result.deck}")
    for backup in backups:
        print(f"backup: {backup}")
    return 0




def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="anki_deck_audit",
        description="Audit Anki decks for grammar-coverage gaps and weak spots.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    pull = sub.add_parser("pull", help="Fetch deck snapshots from AnkiConnect into the JSON cache")
    pull.add_argument("--roots", nargs="*", default=DEFAULT_ROOTS, help="deck name roots (subtree prefixes)")
    pull.add_argument("--url", default=None, help="AnkiConnect base URL (default http://127.0.0.1:8765)")
    pull.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="cache file (default data/cache.json)")
    pull.set_defaults(handler=_cmd_pull)

    audit = sub.add_parser("audit", help="Pull (or reuse the cache) and render the audit report")
    audit.add_argument("--roots", nargs="*", default=DEFAULT_ROOTS, help="deck name roots (subtree prefixes)")
    audit.add_argument("--url", default=None, help="AnkiConnect base URL (default http://127.0.0.1:8765)")
    audit.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="cache file (default data/cache.json)")
    audit.add_argument("--refresh", action="store_true", help="force a fresh pull even if the cache exists")
    audit.add_argument("--report", type=Path, default=None, help="report path (default reports/audit-<date>.md)")
    audit.set_defaults(handler=_cmd_audit)

    importing = sub.add_parser("import-proposal", help="Add proposed cards (Basic, English front) to the decks")
    importing.add_argument("dir", help="proposals/<date> directory with the JSON proposal files")
    importing.add_argument("--url", default=None, help="AnkiConnect base URL (default http://127.0.0.1:8765)")
    importing.add_argument("--dry-run", action="store_true", help="validate and print the plan, write nothing")
    importing.add_argument("--skip-backup", action="store_true", help="skip the per-deck .apkg backup")
    importing.add_argument(
        "--backup-dir",
        type=Path,
        default=Path(f"data/backups/{datetime.now(UTC).date().isoformat()}"),
        help="where .apkg backups go (default data/backups/<date>)",
    )
    importing.set_defaults(handler=_cmd_import_proposal)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())