"""CLI for anki-deck-audit: pull deck snapshots and render audit reports."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import typer

from anki_deck_audit.ankiconnect import AnkiConnect, AnkiConnectError
from anki_deck_audit.commands.audit_examples import audit_examples as run_audit_examples
from anki_deck_audit.commands.audit_examples import render_report as render_example_report
from anki_deck_audit.commands.audit_examples import write_report
from anki_deck_audit.commands.fetch import Datasets
from anki_deck_audit.commands.fetch import fetch as fetch_dataset
from anki_deck_audit.commands.fix_adjective_collocations import fix_adjectives as run_fix_adjectives
from anki_deck_audit.commands.improve_sentences import ImproveRequest
from anki_deck_audit.commands.improve_sentences import improve_sentences as run_improve_sentences
from anki_deck_audit.commands.mine_new import DEFAULT_TOP, MineNewRequest
from anki_deck_audit.commands.mine_new import mine_new as run_mine_new
from anki_deck_audit.commands.render_mining import render as render_mining
from anki_deck_audit.commands.render_mining_by_state import render as render_mining_by_state
from anki_deck_audit.commands.render_proposal import render_dir as render_proposal
from anki_deck_audit.commands.render_sentences import render_dir as render_sentences
from anki_deck_audit.commands.route_word_deck import route_word_deck as run_route_word_deck
from anki_deck_audit.commands.unsuspend_new_words import unsuspend_new_words as run_unsuspend_new_words
from anki_deck_audit.commands.verify_mining import verify as verify_mining
from anki_deck_audit.coverage import analyze_deck
from anki_deck_audit.dictionary import Dictionary, load_dictionary
from anki_deck_audit.importing import (
    import_planned,
    missing_decks,
    plan_notes,
)
from anki_deck_audit.low_words import LOW_INTERVAL_DAYS, select_low_words, to_candidate
from anki_deck_audit.mining import KNOWN_DAYS, analyze_mining
from anki_deck_audit.mining_apply import (
    SPEAKING_WORDS_DECK,
    WORDS_DECK,
    AmendOptions,
    MiningApplyOptions,
    MiningBlockedError,
    MiningVerificationError,
    SuspendOptions,
    apply_mining_fixes,
    apply_mining_sets,
    apply_mining_templates,
    load_mining_sets,
    suspend_amended_words,
    suspend_duplicate_sentences,
)
from anki_deck_audit.mining_author import author_candidates, load_candidates
from anki_deck_audit.morph import paradigm
from anki_deck_audit.performance import (
    card_performance,
    deck_metrics,
    deck_performance,
)
from anki_deck_audit.proposal import load_proposals
from anki_deck_audit.pull import (
    expand_roots,
    load_snapshots,
    pull_deck_state,
    pull_decks,
    pull_note_family,
    save_snapshots,
)
from anki_deck_audit.remedy import (
    LISTENING_DECK,
    MODEL,
    SPEAKING_DECK,
    RemedyApplyOptions,
    RemedyBlockedError,
    RemedyVerificationError,
    apply_sentence_sets,
)
from anki_deck_audit.report import DeckReport, render_report
from anki_deck_audit.sentences import free_slots, load_sentence_sets
from anki_deck_audit.words import rank_weak_words
from anki_deck_audit.writes import DeckChanges

DEFAULT_ROOTS = [
    "_Русский Язык::Грамматика",
    "_Русский Язык::Говорение::Род",
    "_Русский Язык::Говорение::1.7 ChatGPT Grammar",
]
DEFAULT_CACHE = Path("data/cache.json")
DEFAULT_WORDS_DECK = "_Русский Язык::Аудирование (Слова)"
DEFAULT_MINING_DECK = "_Русский Язык::Аудирование::1.5 Sentence Mining"
DEFAULT_DICTIONARY = Path("data/dictionary")
DEFAULT_BACKUP_DIR = Path(f"data/backups/{datetime.now(UTC).date().isoformat()}")
FLAG_OFF = False
FLAG_ON = True


class Defaults:
    """Presentation defaults shared by the command surface."""

    ROWS = 20
    CHUNK = 100
    MAX_OTHER_RANK = 3000
    REVIEW_LIMIT = 80
    SAMPLE = 10
    RATE_DIGITS = 3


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
        backups = DeckChanges(client).backup(decks, args.backup_dir)
    results = import_planned(client, planned)
    for result in results:
        print(f"  added {result.added:3d} -> {result.deck}")
    for backup in backups:
        print(f"backup: {backup}")
    return 0


def _cmd_weak_words(args: argparse.Namespace) -> int:
    client = _client(args.url)
    try:
        note_ids = client.find_notes(f'deck:"{args.deck}"')
    except AnkiConnectError as exc:
        raise SystemExit(f"AnkiConnect error: {exc}") from exc
    if not note_ids:
        raise SystemExit(f"deck not found or empty: {args.deck}")
    snapshot = pull_note_family(client, note_ids, args.deck)
    entries = rank_weak_words(snapshot, tag=args.tag or None)
    note_index = {note.id: note for note in snapshot.notes}
    payload: list[dict[str, Any]] = []
    for entry in entries:
        fields = note_index[entry.note_id].fields
        payload.append(
            {
                "note_id": entry.note_id,
                "word": entry.word,
                "tag": entry.tag,
                "meaning": entry.meaning,
                "leech_tagged": entry.leech_tagged,
                "reviews": entry.word_reviews,
                "agains": entry.word_agains,
                "again_rate": round(entry.again_rate, Defaults.RATE_DIGITS),
                "lapses": entry.word_lapses,
                "free_slots": free_slots(fields),
                "first_example": fields.get("First Exs", ""),
                "forms": [
                    {
                        "text": form.text,
                        "pos": form.pos,
                        "gender": form.gender,
                        "number": form.number,
                        "case": form.case,
                        "tense": form.tense,
                        "person": form.person,
                    }
                    for form in paradigm(entry.word)
                ],
            }
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps({"deck": args.deck, "words": payload}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(f"{len(payload)} weak words -> {args.out}")
    for item in payload[: args.top]:
        print(
            f"  {item['word']:<20} {item['tag']:<5} lapses={item['lapses']:<3} "
            f"again={item['again_rate']:>4.0%} free={','.join(map(str, item['free_slots'])) or '-'}  "
            f"{item['meaning'][:32]}"
        )
    return 0


def _cmd_fill_sentences(args: argparse.Namespace) -> int:
    sets = load_sentence_sets(Path(args.dir))
    if not sets:
        raise SystemExit(f"no sentence-set JSON under {args.dir}")
    client = _client(args.url)
    manifest = args.manifest or Path(f"data/applied/{Path(args.dir).name}.json")
    try:
        report = apply_sentence_sets(
            client,
            sets,
            RemedyApplyOptions(
                dry_run=args.dry_run,
                suspend_words=args.suspend_words,
                backup_dir=args.backup_dir,
                manifest_path=manifest,
                model=args.model,
                listening_deck=args.listening_deck,
                speaking_deck=args.speaking_deck,
            ),
        )
    except RemedyBlockedError as exc:
        for finding in exc.findings:
            print(f"  FINDING {finding}")
        raise SystemExit(str(exc)) from exc
    except RemedyVerificationError as exc:
        raise SystemExit(str(exc)) from exc
    for line in report.lines():
        print(line)
    return 0


def _cmd_mine_candidates(args: argparse.Namespace) -> int:
    client = _client(args.url)
    try:
        mining = pull_deck_state(client, args.mining_deck)
        words = pull_deck_state(client, args.words_deck)
    except AnkiConnectError as exc:
        raise SystemExit(f"AnkiConnect error: {exc}") from exc
    if not mining.notes:
        raise SystemExit(f"deck not found or empty: {args.mining_deck}")
    if not words.notes:
        raise SystemExit(f"deck not found or empty: {args.words_deck}")
    dictionary = Dictionary(load_dictionary(args.dictionary_dir)) if args.dictionary_dir else Dictionary()
    analysis = analyze_mining(
        mining,
        words,
        dictionary=dictionary,
        known_days=args.known_days,
    )
    payload = analysis.payload(
        source={
            "mining_deck": args.mining_deck,
            "words_deck": args.words_deck,
            "known_days": args.known_days,
            "dictionary": str(args.dictionary_dir),
        }
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    stats = analysis.stats
    print(
        f"{stats['candidates']} candidates -> {args.out} "
        f"(known {stats['known']}, weak {stats['weak']}, covered {stats['covered']}, gap {stats['gap']})"
    )
    for pos, count in stats["by_pos"].items():
        print(f"  {pos:<5} {count:4d}")
    for candidate in analysis.candidates[: args.top]:
        state = f"ivl={candidate.interval}" if candidate.interval is not None else "new"
        print(
            f"  {candidate.classification:<4} {candidate.lemma:<18} {candidate.tag:<5} "
            f"{state:<8} {candidate.meaning[:34]:<34} {candidate.best.ru[:48]}"
        )
    return 0


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


def _cmd_low_words(args: argparse.Namespace) -> int:
    client = _client(args.url)
    try:
        words = pull_deck_state(client, args.words_deck)
    except AnkiConnectError as exc:
        raise SystemExit(f"AnkiConnect error: {exc}") from exc
    dictionary = Dictionary(load_dictionary(args.dictionary_dir)) if args.dictionary_dir else Dictionary()
    low = select_low_words(words, dictionary, max_interval=args.max_interval)
    if args.limit:
        low = low[: args.limit]
    fields = {note.id: dict(note.fields) for note in words.notes}
    result = author_candidates([to_candidate(item) for item in low], dictionary, fields)
    args.out.mkdir(parents=True, exist_ok=True)
    for old in sorted(args.out.glob("*.json")):
        old.unlink()
    for index, start in enumerate(range(0, len(result.sets), args.chunk), start=1):
        chunk = result.sets[start : start + args.chunk]
        _write_json(args.out / f"{index:02d}-sets.json", [item.to_payload() for item in chunk])
    selection = args.selection or Path(f"{args.out}-selection.json")
    _write_json(
        selection,
        {
            "applied": datetime.now(UTC).date().isoformat(),
            "updated": [
                {
                    "note_id": item.note_id,
                    "lemma": item.lemma,
                    "word": item.word,
                    "interval": item.interval,
                    "reps": item.reps,
                    "free_slots": item.free_slots,
                }
                for item in low
            ],
            "stats": result.stats,
        },
    )
    _write_json(
        args.out / "summary.json",
        {
            "stats": result.stats,
            "findings": list(result.findings),
            "skipped_full": list(result.skipped_full),
            "skipped_nonword": list(result.skipped_nonword),
            "selection": str(selection),
        },
    )
    print(f"{len(low)} low-stability words -> {args.out}; authored {result.stats['authored']} sets")
    print(
        f"  findings: {result.stats['findings']}, already full: {result.stats['skipped_full']}, "
        f"non-words: {result.stats['skipped_nonword']}, selection: {selection}"
    )
    for finding in result.findings[: args.top]:
        print(f"  FINDING {finding}")
    return 0


def _mining_apply_options(args: argparse.Namespace, manifest: Path) -> MiningApplyOptions:
    return MiningApplyOptions(
        dry_run=args.dry_run,
        backup_dir=args.backup_dir,
        manifest_path=manifest,
        model=args.model,
        words_deck=args.words_deck,
        speaking_words_deck=args.speaking_words_deck,
    )


def _cmd_low_words_apply(args: argparse.Namespace) -> int:
    sets = load_mining_sets(Path(args.dir))
    if not sets:
        raise SystemExit(f"no authored low-word sets under {args.dir}")
    client = _client(args.url)
    manifest = args.manifest or Path(f"data/applied/{Path(args.dir).name}-low-words.json")
    selection = args.selection or Path(f"{args.dir}-selection.json")
    try:
        report = apply_mining_sets(client, sets, _mining_apply_options(args, manifest))
    except MiningBlockedError as exc:
        for finding in exc.findings:
            print(f"  FINDING {finding}")
        raise SystemExit(str(exc)) from exc
    except MiningVerificationError as exc:
        raise SystemExit(str(exc)) from exc
    for line in report.lines():
        print(line)
    if not args.dry_run:
        suspend_report = suspend_amended_words(
            client,
            selection,
            AmendOptions(
                dry_run=False,
                backup_dir=args.backup_dir,
                out_manifest=Path(f"data/applied/{Path(args.dir).name}-suspensions.json"),
                words_deck=args.words_deck,
            ),
        )
        print(
            f"  {suspend_report['suspended']} listening word cards suspended "
            f"({suspend_report['already_suspended']} already suspended)"
        )
        if args.sync:
            try:
                client.sync()
                print("normal AnkiWeb sync requested")
            except AnkiConnectError as exc:
                raise SystemExit(f"sync failed (no full sync forced): {exc}") from exc
    return 0


def _cmd_mine_author(args: argparse.Namespace) -> int:
    candidates = load_candidates(args.candidates)
    if args.classification:
        wanted = args.classification.upper()
        candidates = [item for item in candidates if item.classification == wanted]
    if args.limit:
        candidates = candidates[: args.limit]
    dictionary = Dictionary(load_dictionary(args.dictionary_dir)) if args.dictionary_dir else Dictionary()
    client = _client(args.url)
    try:
        words = pull_deck_state(client, args.words_deck)
    except AnkiConnectError as exc:
        raise SystemExit(f"AnkiConnect error: {exc}") from exc
    fields_by_note = {note.id: dict(note.fields) for note in words.notes}
    result = author_candidates(candidates, dictionary, fields_by_note)
    args.out.mkdir(parents=True, exist_ok=True)
    for old in sorted(args.out.glob("*.json")):
        old.unlink()
    for index, start in enumerate(range(0, len(result.sets), args.chunk), start=1):
        chunk = result.sets[start : start + args.chunk]
        _write_json(
            args.out / f"{index:02d}-sets.json",
            [item.to_payload() for item in chunk],
        )
    _write_json(
        args.out / "summary.json",
        {
            "stats": result.stats,
            "findings": list(result.findings),
            "skipped_full": list(result.skipped_full),
            "skipped_nonword": list(result.skipped_nonword),
        },
    )
    print(
        f"authored {result.stats['authored']} sets "
        f"({result.stats['gap']} GAP, {result.stats['weak']} WEAK) -> {args.out}"
    )
    print(
        f"  findings: {result.stats['findings']}, already full: {result.stats['skipped_full']}, "
        f"non-words: {result.stats['skipped_nonword']}"
    )
    for finding in result.findings[: args.top]:
        print(f"  FINDING {finding}")
    return 0


def _cmd_mine_apply(args: argparse.Namespace) -> int:
    sets = load_mining_sets(Path(args.dir))
    if not sets:
        raise SystemExit(f"no authored mining sets under {args.dir}")
    client = _client(args.url)
    manifest = args.manifest or Path(f"data/applied/{Path(args.dir).name}-mining.json")
    try:
        report = apply_mining_sets(client, sets, _mining_apply_options(args, manifest))
    except MiningBlockedError as exc:
        for finding in exc.findings:
            print(f"  FINDING {finding}")
        raise SystemExit(str(exc)) from exc
    except MiningVerificationError as exc:
        raise SystemExit(str(exc)) from exc
    for line in report.lines():
        print(line)
    if args.sync and not args.dry_run:
        try:
            client.sync()
            print("normal AnkiWeb sync requested")
        except AnkiConnectError as exc:
            raise SystemExit(f"sync failed (no full sync forced): {exc}") from exc
    return 0


def _cmd_mine_templates(args: argparse.Namespace) -> int:
    client = _client(args.url)
    manifest = args.manifest or Path(f"data/applied/{datetime.now(UTC).date().isoformat()}-mining-templates.json")
    written = apply_mining_templates(
        client,
        dry_run=args.dry_run,
        manifest_path=manifest,
        model=args.model,
    )
    mode = "DRY RUN — nothing written" if args.dry_run else "applied"
    print(f"{mode}: templates {', '.join(written) or '(already current)'}")
    if not args.dry_run:
        print(f"  manifest: {manifest}")
    return 0


def _cmd_mine_fix(args: argparse.Namespace) -> int:
    client = _client(args.url)
    fixes_path = Path(args.fixes)
    manifest = args.manifest or Path("data/applied") / f"{fixes_path.stem}-applied.json"
    report = apply_mining_fixes(
        client,
        fixes_path,
        dry_run=args.dry_run,
        manifest_path=manifest,
        words_deck=args.words_deck,
    )
    mode = "DRY RUN — nothing written" if args.dry_run else "applied"
    print(
        f"{mode}: {len(report['updated'])} glosses, "
        f"{len(report.get('updated_words', []))} headwords, "
        f"{len(report.get('updated_sentences', []))} sentence sets, "
        f"{len(report['deleted'])} deletions, {len(report['missing'])} missing/ambiguous"
    )
    for item in report["missing"][:20]:
        print(f"  MISSING {item}")
    if not args.dry_run:
        print(f"  manifest: {manifest}")
    return 0


def _finish(args: argparse.Namespace, client: AnkiConnect, out_manifest: Path) -> None:
    if not args.dry_run:
        print(f"  manifest: {out_manifest}")
        if args.sync:
            try:
                client.sync()
                print("normal AnkiWeb sync requested")
            except AnkiConnectError as exc:
                raise SystemExit(f"sync failed (no full sync forced): {exc}") from exc


def _cmd_mine_suspend(args: argparse.Namespace) -> int:
    client = _client(args.url)
    out_manifest = args.out or Path(f"data/applied/{datetime.now(UTC).date().isoformat()}-mining-word-suspensions.json")
    report = suspend_amended_words(
        client,
        Path(args.manifest),
        AmendOptions(
            dry_run=args.dry_run,
            backup_dir=args.backup_dir,
            out_manifest=out_manifest,
            words_deck=args.words_deck,
            include_created=args.include_created,
        ),
    )
    mode = "DRY RUN — nothing written" if args.dry_run else "applied"
    print(
        f"{mode}: {report['suspended']} word cards suspended "
        f"({report['already_suspended']} already suspended, {report['ord0_cards']} ord 0 cards)"
    )
    _finish(args, client, out_manifest)
    return 0


def _cmd_mine_dedupe(args: argparse.Namespace) -> int:
    client = _client(args.url)
    out_manifest = args.out or Path(f"data/applied/{datetime.now(UTC).date().isoformat()}-mining-dedupe.json")
    report = suspend_duplicate_sentences(
        client,
        Path(args.manifest),
        SuspendOptions(
            dry_run=args.dry_run,
            backup_dir=args.backup_dir,
            out_manifest=out_manifest,
            words_deck=args.words_deck,
        ),
    )
    mode = "DRY RUN — nothing written" if args.dry_run else "applied"
    print(f"{mode}: {report['suspended']} duplicate sentence cards suspended")
    for item in report["duplicates"][:20]:
        print(f"  {item['word']}: slot {item['slot']} {item['sentence']}")
    _finish(args, client, out_manifest)
    return 0


app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Audit Anki decks for grammar-coverage gaps and weak spots.",
)


def _namespace(**values: Any) -> argparse.Namespace:
    """Build the handler's argument object from a Typer command."""
    return argparse.Namespace(**values)


@app.command()
def pull(
    roots: list[str] = typer.Option([], "--roots", help="deck name roots (subtree prefixes)"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
    cache: Path = typer.Option(DEFAULT_CACHE, "--cache", help="cache file"),
) -> None:
    """Fetch deck snapshots from AnkiConnect into the JSON cache."""
    raise typer.Exit(_cmd_pull(_namespace(roots=roots or DEFAULT_ROOTS, url=url, cache=cache)))


@app.command()
def audit(
    roots: list[str] = typer.Option([], "--roots", help="deck name roots (subtree prefixes)"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
    cache: Path = typer.Option(DEFAULT_CACHE, "--cache", help="cache file"),
    refresh: bool = typer.Option(FLAG_OFF, "--refresh", help="force a fresh pull even if the cache exists"),
    report: Path | None = typer.Option(None, "--report", help="report path (default reports/audit-<date>.md)"),
) -> None:
    """Pull (or reuse the cache) and render the audit report."""
    raise typer.Exit(
        _cmd_audit(
            _namespace(
                roots=roots or DEFAULT_ROOTS,
                url=url,
                cache=cache,
                refresh=refresh,
                report=report,
            )
        )
    )


@app.command("import-proposal")
def import_proposal(
    directory: Path = typer.Argument(..., help="proposals/<date> directory with the JSON proposal files"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
    dry_run: bool = typer.Option(FLAG_OFF, "--dry-run", help="validate and print the plan, write nothing"),
    skip_backup: bool = typer.Option(FLAG_OFF, "--skip-backup", help="skip the per-deck .apkg backup"),
    backup_dir: Path = typer.Option(DEFAULT_BACKUP_DIR, "--backup-dir", help="where .apkg backups go"),
) -> None:
    """Add proposed cards (Basic, English front) to the decks."""
    raise typer.Exit(
        _cmd_import_proposal(
            _namespace(
                dir=str(directory),
                url=url,
                dry_run=dry_run,
                skip_backup=skip_backup,
                backup_dir=backup_dir,
            )
        )
    )


@app.command("weak-words")
def weak_words(
    deck: str = typer.Option(DEFAULT_WORDS_DECK, "--deck", help="vocabulary deck"),
    tag: str = typer.Option("leech", "--tag", help="tag whose notes are always included (empty disables)"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
    out: Path = typer.Option(Path("data/weak-words.json"), "--out", help="analysis output path"),
    top: int = typer.Option(Defaults.ROWS, "--top", help="rows to print"),
) -> None:
    """Rank the vocabulary notes the owner keeps failing."""
    raise typer.Exit(_cmd_weak_words(_namespace(deck=deck, tag=tag, url=url, out=out, top=top)))


@app.command("fill-sentences")
def fill_sentences(
    directory: Path = typer.Argument(..., help="directory of sentence-set JSON files"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
    dry_run: bool = typer.Option(FLAG_OFF, "--dry-run", help="validate and print the plan, write nothing"),
    suspend_words: bool = typer.Option(
        FLAG_OFF, "--suspend-words", help="suspend the listening word card of each fixed note"
    ),
    model: str = typer.Option(MODEL, "--model", help="note type"),
    listening_deck: str = typer.Option(LISTENING_DECK, "--listening-deck", help="listening sentence deck"),
    speaking_deck: str = typer.Option(SPEAKING_DECK, "--speaking-deck", help="speaking sentence deck"),
    backup_dir: Path = typer.Option(DEFAULT_BACKUP_DIR, "--backup-dir", help="where .apkg backups go"),
    manifest: Path | None = typer.Option(None, "--manifest", help="applied-state record"),
) -> None:
    """Write authored sentence sets into empty example slots."""
    raise typer.Exit(
        _cmd_fill_sentences(
            _namespace(
                dir=str(directory),
                url=url,
                dry_run=dry_run,
                suspend_words=suspend_words,
                model=model,
                listening_deck=listening_deck,
                speaking_deck=speaking_deck,
                backup_dir=backup_dir,
                manifest=manifest,
            )
        )
    )


@app.command("mine-candidates")
def mine_candidates(
    mining_deck: str = typer.Option(DEFAULT_MINING_DECK, "--mining-deck", help="mined-sentence deck"),
    words_deck: str = typer.Option(DEFAULT_WORDS_DECK, "--words-deck", help="vocabulary deck"),
    dictionary_dir: Path = typer.Option(DEFAULT_DICTIONARY, "--dictionary-dir", help="OpenRussian CSV directory"),
    known_days: int = typer.Option(KNOWN_DAYS, "--known-days", help="known cutoff in days"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
    out: Path = typer.Option(Path("data/mining-candidates.json"), "--out", help="candidate JSON output"),
    top: int = typer.Option(Defaults.ROWS, "--top", help="rows to print"),
) -> None:
    """Classify every Sentence Mining content word against the vocabulary deck."""
    raise typer.Exit(
        _cmd_mine_candidates(
            _namespace(
                mining_deck=mining_deck,
                words_deck=words_deck,
                dictionary_dir=dictionary_dir,
                known_days=known_days,
                url=url,
                out=out,
                top=top,
            )
        )
    )


@app.command("low-words")
def low_words(
    words_deck: str = typer.Option(DEFAULT_WORDS_DECK, "--words-deck", help="vocabulary deck"),
    dictionary_dir: Path = typer.Option(DEFAULT_DICTIONARY, "--dictionary-dir", help="OpenRussian CSV directory"),
    max_interval: int = typer.Option(LOW_INTERVAL_DAYS, "--max-interval", help="low cutoff in days"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
    out: Path = typer.Option(Path("remedy/2026-11-15"), "--out", help="authored-set output directory"),
    selection: Path | None = typer.Option(None, "--selection", help="selection manifest path"),
    limit: int = typer.Option(0, "--limit", help="author only the first N low words (0 = all)"),
    chunk: int = typer.Option(Defaults.CHUNK, "--chunk", help="sets per JSON file"),
    top: int = typer.Option(Defaults.ROWS, "--top", help="findings to print"),
) -> None:
    """Author sentences for active low-stability vocabulary word cards."""
    raise typer.Exit(
        _cmd_low_words(
            _namespace(
                words_deck=words_deck,
                dictionary_dir=dictionary_dir,
                max_interval=max_interval,
                url=url,
                out=out,
                selection=selection,
                limit=limit,
                chunk=chunk,
                top=top,
            )
        )
    )


@app.command("low-words-apply")
def low_words_apply(
    directory: Path = typer.Argument(..., help="directory of authored low-word JSON files"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
    dry_run: bool = typer.Option(FLAG_OFF, "--dry-run", help="validate and print the plan, write nothing"),
    selection: Path | None = typer.Option(None, "--selection", help="selection manifest (all low notes)"),
    model: str = typer.Option(MODEL, "--model", help="note type"),
    words_deck: str = typer.Option(DEFAULT_WORDS_DECK, "--words-deck", help="listening word deck"),
    speaking_words_deck: str = typer.Option(SPEAKING_WORDS_DECK, "--speaking-words-deck", help="speaking word deck"),
    backup_dir: Path = typer.Option(DEFAULT_BACKUP_DIR, "--backup-dir", help="where .apkg backups go"),
    manifest: Path | None = typer.Option(None, "--manifest", help="applied-state record"),
    sync: bool = typer.Option(FLAG_OFF, "--sync", help="request a normal AnkiWeb sync"),
) -> None:
    """Apply a low-stability batch and suspend its listening word cards."""
    raise typer.Exit(
        _cmd_low_words_apply(
            _namespace(
                dir=str(directory),
                url=url,
                dry_run=dry_run,
                selection=selection,
                model=model,
                words_deck=words_deck,
                speaking_words_deck=speaking_words_deck,
                backup_dir=backup_dir,
                manifest=manifest,
                sync=sync,
            )
        )
    )


@app.command("mine-author")
def mine_author(
    candidates: Path = typer.Option(Path("data/mining-candidates.json"), "--candidates", help="candidate JSON"),
    dictionary_dir: Path = typer.Option(DEFAULT_DICTIONARY, "--dictionary-dir", help="OpenRussian CSV directory"),
    words_deck: str = typer.Option(DEFAULT_WORDS_DECK, "--words-deck", help="vocabulary deck"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
    out: Path = typer.Option(Path("mining/2026-11-15"), "--out", help="authored-set output directory"),
    classification: str | None = typer.Option(None, "--classification", help="author only weak or gap"),
    limit: int = typer.Option(0, "--limit", help="author only the first N candidates (0 = all)"),
    chunk: int = typer.Option(Defaults.CHUNK, "--chunk", help="sets per JSON file"),
    top: int = typer.Option(Defaults.ROWS, "--top", help="findings to print"),
) -> None:
    """Author contrast sentences for mining candidates."""
    raise typer.Exit(
        _cmd_mine_author(
            _namespace(
                candidates=candidates,
                dictionary_dir=dictionary_dir,
                words_deck=words_deck,
                url=url,
                out=out,
                classification=classification,
                limit=limit,
                chunk=chunk,
                top=top,
            )
        )
    )


@app.command("mine-apply")
def mine_apply(
    directory: Path = typer.Argument(..., help="directory of authored mining-set JSON files"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
    dry_run: bool = typer.Option(FLAG_OFF, "--dry-run", help="validate and print the plan, write nothing"),
    model: str = typer.Option("Russian Vocabulary", "--model", help="note type"),
    words_deck: str = typer.Option(WORDS_DECK, "--words-deck", help="listening word deck"),
    speaking_words_deck: str = typer.Option(SPEAKING_WORDS_DECK, "--speaking-words-deck", help="speaking word deck"),
    backup_dir: Path = typer.Option(DEFAULT_BACKUP_DIR, "--backup-dir", help="where .apkg backups go"),
    manifest: Path | None = typer.Option(None, "--manifest", help="applied-state record"),
    sync: bool = typer.Option(FLAG_OFF, "--sync", help="request a normal AnkiWeb sync after applying"),
) -> None:
    """Apply authored mining sets (dry-run first)."""
    raise typer.Exit(
        _cmd_mine_apply(
            _namespace(
                dir=str(directory),
                url=url,
                dry_run=dry_run,
                model=model,
                words_deck=words_deck,
                speaking_words_deck=speaking_words_deck,
                backup_dir=backup_dir,
                manifest=manifest,
                sync=sync,
            )
        )
    )


@app.command("mine-templates")
def mine_templates(
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
    dry_run: bool = typer.Option(FLAG_OFF, "--dry-run", help="print the templates, write nothing"),
    model: str = typer.Option("Russian Vocabulary", "--model", help="note type"),
    manifest: Path | None = typer.Option(None, "--manifest", help="applied-state record"),
) -> None:
    """Update the mining sentence templates to top-level TTS."""
    raise typer.Exit(_cmd_mine_templates(_namespace(url=url, dry_run=dry_run, model=model, manifest=manifest)))


@app.command("mine-fix")
def mine_fix(
    fixes: Path = typer.Argument(..., help="JSON with meanings/delete/sentences patches"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
    dry_run: bool = typer.Option(FLAG_OFF, "--dry-run", help="print the plan, write nothing"),
    words_deck: str = typer.Option(WORDS_DECK, "--words-deck", help="vocabulary deck"),
    manifest: Path | None = typer.Option(None, "--manifest", help="applied-state record"),
) -> None:
    """Fill missing glosses, delete non-word notes, and patch authored fields."""
    raise typer.Exit(
        _cmd_mine_fix(_namespace(fixes=str(fixes), url=url, dry_run=dry_run, words_deck=words_deck, manifest=manifest))
    )


@app.command("mine-suspend")
def mine_suspend(
    manifest: Path = typer.Option(..., "--manifest", help="mining apply manifest whose notes get suspended"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
    dry_run: bool = typer.Option(FLAG_OFF, "--dry-run", help="print the plan, write nothing"),
    sync: bool = typer.Option(FLAG_OFF, "--sync", help="request a normal AnkiWeb sync"),
    include_created: bool = typer.Option(FLAG_OFF, "--include-created", help="also suspend the batch's new GAP notes"),
    words_deck: str = typer.Option(WORDS_DECK, "--words-deck", help="vocabulary deck"),
    backup_dir: Path = typer.Option(DEFAULT_BACKUP_DIR, "--backup-dir", help="where .apkg backups go"),
    out: Path | None = typer.Option(None, "--out", help="suspension manifest path"),
) -> None:
    """Suspend the listening word cards of the notes a mining batch amended."""
    raise typer.Exit(
        _cmd_mine_suspend(
            _namespace(
                manifest=manifest,
                url=url,
                dry_run=dry_run,
                sync=sync,
                include_created=include_created,
                words_deck=words_deck,
                backup_dir=backup_dir,
                out=out,
            )
        )
    )


@app.command("mine-dedupe")
def mine_dedupe(
    manifest: Path = typer.Option(..., "--manifest", help="mining apply manifest to scan"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
    dry_run: bool = typer.Option(FLAG_OFF, "--dry-run", help="print the plan, write nothing"),
    sync: bool = typer.Option(FLAG_OFF, "--sync", help="request a normal AnkiWeb sync"),
    words_deck: str = typer.Option(WORDS_DECK, "--words-deck", help="vocabulary deck"),
    backup_dir: Path = typer.Option(DEFAULT_BACKUP_DIR, "--backup-dir", help="where .apkg backups go"),
    out: Path | None = typer.Option(None, "--out", help="dedupe manifest path"),
) -> None:
    """Suspend new sentence cards whose text duplicates a preexisting mined card."""
    raise typer.Exit(
        _cmd_mine_dedupe(
            _namespace(
                manifest=manifest,
                url=url,
                dry_run=dry_run,
                sync=sync,
                words_deck=words_deck,
                backup_dir=backup_dir,
                out=out,
            )
        )
    )


@app.command()
def sync(
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
) -> None:
    """Request a normal AnkiWeb sync (never a full sync)."""
    client = _client(url)
    try:
        client.sync()
    except AnkiConnectError as exc:
        raise SystemExit(f"sync failed (no full sync forced): {exc}") from exc
    print("normal AnkiWeb sync requested")


def _fetch_dataset(target: Path, dataset: Any, label: str) -> None:
    written = fetch_dataset(target, dataset)
    print(f"{len(written)} {label} in {target}")


@app.command()
def dictionary(
    target: Path = typer.Option(Path("data/dictionary"), "--out", help="target directory"),
) -> None:
    """Download the OpenRussian stress and gloss tables."""
    _fetch_dataset(target, Datasets.DICTIONARY, "tables")


@app.command()
def tatoeba(
    target: Path = typer.Option(Path("data/tatoeba"), "--out", help="target directory"),
) -> None:
    """Download the Tatoeba Russian–English sentence pairs."""
    _fetch_dataset(target, Datasets.TATOEBA, "files")


@app.command("improve-sentences")
def improve_sentences_command(
    selection: Path = typer.Option(Path("remedy/2026-11-15-selection.json"), "--selection"),
    corpus_dir: Path = typer.Option(Path("data/tatoeba"), "--corpus-dir"),
    out: Path = typer.Option(Path("remedy/2026-11-15-quality.json"), "--out"),
    words_deck: str = typer.Option(DEFAULT_WORDS_DECK, "--words-deck"),
    max_other_rank: int = typer.Option(Defaults.MAX_OTHER_RANK, "--max-other-rank"),
    limit: int = typer.Option(0, "--limit"),
) -> None:
    """Replace lazy examples with corpus sentences."""
    raise typer.Exit(
        run_improve_sentences(
            ImproveRequest(
                selection_path=selection,
                corpus_dir=corpus_dir,
                out_path=out,
                words_deck=words_deck,
                max_other_rank=max_other_rank,
                limit=limit,
            )
        )
    )


@app.command("fix-adjectives")
def fix_adjectives_command(
    selection: Path = typer.Argument(..., help="selection manifest"),
    out: Path = typer.Argument(..., help="output sentences JSON"),
) -> None:
    """Use the first example's noun collocation for adjective slots."""
    raise typer.Exit(run_fix_adjectives(selection_path=selection, out_path=out))


@app.command("route-word-deck")
def route_word_deck_command(
    deck: str = typer.Option(WORDS_DECK, "--deck"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
    dry_run: bool = typer.Option(FLAG_OFF, "--dry-run"),
    backup_dir: Path = typer.Option(DEFAULT_BACKUP_DIR, "--backup-dir"),
    manifest: Path | None = typer.Option(None, "--manifest"),
) -> None:
    """Move stray sentence cards out of the word deck."""
    raise typer.Exit(
        run_route_word_deck(
            client=_client(url),
            deck=deck,
            dry_run=dry_run,
            backup_dir=backup_dir,
            manifest=manifest,
        )
    )


@app.command("unsuspend-new-words")
def unsuspend_new_words_command(
    deck: str = typer.Option(WORDS_DECK, "--deck"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
    dry_run: bool = typer.Option(FLAG_OFF, "--dry-run"),
    backup_dir: Path = typer.Option(DEFAULT_BACKUP_DIR, "--backup-dir"),
    manifest: Path | None = typer.Option(None, "--manifest"),
) -> None:
    """Release never-seen suspended word cards."""
    raise typer.Exit(
        run_unsuspend_new_words(
            client=_client(url),
            deck=deck,
            dry_run=dry_run,
            backup_dir=backup_dir,
            manifest=manifest,
        )
    )


@app.command("mine-verify")
def mine_verify(
    manifest: Path = typer.Argument(..., help="mining apply manifest"),
    fixes: Path | None = typer.Option(None, "--fixes", help="fixes JSON with deleted notes"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
) -> None:
    """Verify a mining apply manifest against the live collection."""
    failures = verify_mining(manifest, _client(url), fixes)
    for failure in failures[:50]:
        print(f"  FAIL {failure}")
    raise typer.Exit(1 if failures else 0)


@app.command("mine-review")
def mine_review(
    source: Path = typer.Option(Path("data/mining-candidates.json"), "--source"),
    target: Path = typer.Option(Path("mining/candidates.md"), "--out"),
    limit: int = typer.Option(Defaults.REVIEW_LIMIT, "--limit"),
) -> None:
    """Render the mining candidate list for review."""
    print(render_mining(source, target, limit=limit))


@app.command("mine-by-state")
def mine_by_state(
    source: Path = typer.Option(Path("data/mining-candidates.json"), "--source"),
    target: Path = typer.Option(Path("mining/candidates-by-state.md"), "--out"),
) -> None:
    """Render mining candidates ordered by word-card interval."""
    print(render_mining_by_state(source, target))


@app.command("sentences-review")
def sentences_review(
    directory: Path = typer.Argument(..., help="sentence-set directory"),
    words: Path = typer.Option(Path("data/weak-words.json"), "--words"),
) -> None:
    """Render a sentence batch for review."""
    print(render_sentences(directory, words))


@app.command()
def proposal(
    directory: Path = typer.Argument(..., help="proposals/<date> directory"),
) -> None:
    """Render a proposal batch for review."""
    print(render_proposal(directory))


@app.command("audit-examples")
def audit_examples_command(
    deck: str = typer.Option(DEFAULT_WORDS_DECK, "--deck", help="vocabulary deck"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
    out: Path | None = typer.Option(None, "--out", help="write the JSON report"),
    sample: int = typer.Option(Defaults.SAMPLE, "--sample", help="samples per class"),
) -> None:
    """Audit example sentences for stress, filler, paradigm and band defects."""
    report = run_audit_examples(client=_client(url), deck=deck, sample=sample)
    print(render_example_report(report), end="")
    if out is not None:
        print(f"report: {write_report(report, out)}")


@app.command("mine-new")
def mine_new_command(
    since: str | None = typer.Option(None, "--since", help="cutoff date (YYYY-MM-DD) for new mined notes"),
    mining_deck: str = typer.Option(DEFAULT_MINING_DECK, "--mining-deck"),
    words_deck: str = typer.Option(DEFAULT_WORDS_DECK, "--words-deck"),
    dictionary_dir: Path = typer.Option(DEFAULT_DICTIONARY, "--dictionary-dir"),
    known_days: int = typer.Option(KNOWN_DAYS, "--known-days"),
    out: Path = typer.Option(Path("data/mining-new.json"), "--out"),
    top: int = typer.Option(DEFAULT_TOP, "--top"),
    url: str | None = typer.Option(None, "--url", help="AnkiConnect base URL"),
) -> None:
    """Find GAP words introduced by mined notes added since a cutoff."""
    raise typer.Exit(
        run_mine_new(
            client=_client(url),
            request=MineNewRequest(
                since=since,
                mining_deck=mining_deck,
                words_deck=words_deck,
                dictionary_dir=dictionary_dir,
                known_days=known_days,
                out=out,
                top=top,
            ),
        )
    )
