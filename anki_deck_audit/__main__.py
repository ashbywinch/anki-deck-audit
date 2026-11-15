"""CLI for anki-deck-audit: pull deck snapshots and render audit reports."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from anki_deck_audit.ankiconnect import AnkiConnect, AnkiConnectError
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
    MiningBlockedError,
    MiningVerificationError,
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
                "again_rate": round(entry.again_rate, 3),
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
            dry_run=args.dry_run,
            suspend_words=args.suspend_words,
            backup_dir=args.backup_dir,
            manifest_path=manifest,
            model=args.model,
            listening_deck=args.listening_deck,
            speaking_deck=args.speaking_deck,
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
    print(
        f"{len(low)} low-stability words -> {args.out}; authored {result.stats['authored']} sets"
    )
    print(
        f"  findings: {result.stats['findings']}, already full: {result.stats['skipped_full']}, "
        f"non-words: {result.stats['skipped_nonword']}, selection: {selection}"
    )
    for finding in result.findings[: args.top]:
        print(f"  FINDING {finding}")
    return 0


def _cmd_low_words_apply(args: argparse.Namespace) -> int:
    sets = load_mining_sets(Path(args.dir))
    if not sets:
        raise SystemExit(f"no authored low-word sets under {args.dir}")
    client = _client(args.url)
    manifest = args.manifest or Path(f"data/applied/{Path(args.dir).name}-low-words.json")
    selection = args.selection or Path(f"{args.dir}-selection.json")
    try:
        report = apply_mining_sets(
            client,
            sets,
            dry_run=args.dry_run,
            backup_dir=args.backup_dir,
            manifest_path=manifest,
            model=args.model,
            words_deck=args.words_deck,
            speaking_words_deck=args.speaking_words_deck,
        )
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
            dry_run=False,
            backup_dir=args.backup_dir,
            out_manifest=Path(f"data/applied/{Path(args.dir).name}-suspensions.json"),
            words_deck=args.words_deck,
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
        report = apply_mining_sets(
            client,
            sets,
            dry_run=args.dry_run,
            backup_dir=args.backup_dir,
            manifest_path=manifest,
            model=args.model,
            words_deck=args.words_deck,
            speaking_words_deck=args.speaking_words_deck,
        )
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
    manifest = args.manifest or Path(f"data/applied/{datetime.now(UTC).date().isoformat()}-mining-fixes.json")
    report = apply_mining_fixes(
        client,
        Path(args.fixes),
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


def _cmd_mine_suspend(args: argparse.Namespace) -> int:
    client = _client(args.url)
    out_manifest = args.out or Path(
        f"data/applied/{datetime.now(UTC).date().isoformat()}-mining-word-suspensions.json"
    )
    report = suspend_amended_words(
        client,
        Path(args.manifest),
        dry_run=args.dry_run,
        backup_dir=args.backup_dir,
        out_manifest=out_manifest,
        words_deck=args.words_deck,
        include_created=args.include_created,
    )
    mode = "DRY RUN — nothing written" if args.dry_run else "applied"
    print(
        f"{mode}: {report['suspended']} word cards suspended "
        f"({report['already_suspended']} already suspended, {report['ord0_cards']} ord 0 cards)"
    )
    if not args.dry_run:
        print(f"  manifest: {out_manifest}")
        if args.sync:
            try:
                client.sync()
                print("normal AnkiWeb sync requested")
            except AnkiConnectError as exc:
                raise SystemExit(f"sync failed (no full sync forced): {exc}") from exc
    return 0


def _cmd_mine_dedupe(args: argparse.Namespace) -> int:
    client = _client(args.url)
    out_manifest = args.out or Path(
        f"data/applied/{datetime.now(UTC).date().isoformat()}-mining-dedupe.json"
    )
    report = suspend_duplicate_sentences(
        client,
        Path(args.manifest),
        dry_run=args.dry_run,
        backup_dir=args.backup_dir,
        out_manifest=out_manifest,
        words_deck=args.words_deck,
    )
    mode = "DRY RUN — nothing written" if args.dry_run else "applied"
    print(f"{mode}: {report['suspended']} duplicate sentence cards suspended")
    for item in report["duplicates"][:20]:
        print(f"  {item['word']}: slot {item['slot']} {item['sentence']}")
    if not args.dry_run:
        print(f"  manifest: {out_manifest}")
        if args.sync:
            try:
                client.sync()
                print("normal AnkiWeb sync requested")
            except AnkiConnectError as exc:
                raise SystemExit(f"sync failed (no full sync forced): {exc}") from exc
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

    weak = sub.add_parser("weak-words", help="Rank the vocabulary notes the owner keeps failing")
    weak.add_argument("--deck", default=DEFAULT_WORDS_DECK, help=f"vocabulary deck (default {DEFAULT_WORDS_DECK})")
    weak.add_argument("--tag", default="leech", help="tag whose notes are always included (empty string disables)")
    weak.add_argument("--url", default=None, help="AnkiConnect base URL (default http://127.0.0.1:8765)")
    weak.add_argument("--out", type=Path, default=Path("data/weak-words.json"), help="analysis output path")
    weak.add_argument("--top", type=int, default=20, help="rows to print (default 20)")
    weak.set_defaults(handler=_cmd_weak_words)

    fill = sub.add_parser("fill-sentences", help="Write authored sentence sets into empty example slots")
    fill.add_argument("dir", help="directory of sentence-set JSON files")
    fill.add_argument("--url", default=None, help="AnkiConnect base URL (default http://127.0.0.1:8765)")
    fill.add_argument("--dry-run", action="store_true", help="validate and print the plan, write nothing")
    fill.add_argument("--suspend-words", action="store_true", help="suspend the listening word card of each fixed note")
    fill.add_argument("--model", default=MODEL, help=f"note type (default {MODEL})")
    fill.add_argument(
        "--listening-deck", default=LISTENING_DECK, help=f"listening sentence deck (default {LISTENING_DECK})"
    )
    fill.add_argument(
        "--speaking-deck", default=SPEAKING_DECK, help=f"speaking sentence deck (default {SPEAKING_DECK})"
    )
    fill.add_argument(
        "--backup-dir",
        type=Path,
        default=Path(f"data/backups/{datetime.now(UTC).date().isoformat()}"),
        help="where .apkg backups go (default data/backups/<date>)",
    )
    fill.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="applied-state record (default data/applied/<batch-dir-name>.json)",
    )
    fill.set_defaults(handler=_cmd_fill_sentences)

    mine = sub.add_parser(
        "mine-candidates",
        help="Classify every Sentence Mining content word against the vocabulary deck",
    )
    mine.add_argument(
        "--mining-deck", default=DEFAULT_MINING_DECK, help=f"mined-sentence deck (default {DEFAULT_MINING_DECK})"
    )
    mine.add_argument(
        "--words-deck", default=DEFAULT_WORDS_DECK, help=f"vocabulary deck (default {DEFAULT_WORDS_DECK})"
    )
    mine.add_argument("--dictionary-dir", type=Path, default=DEFAULT_DICTIONARY, help="OpenRussian CSV directory")
    mine.add_argument("--known-days", type=int, default=KNOWN_DAYS, help=f"known cutoff in days (default {KNOWN_DAYS})")
    mine.add_argument("--url", default=None, help="AnkiConnect base URL (default http://127.0.0.1:8765)")
    mine.add_argument("--out", type=Path, default=Path("data/mining-candidates.json"), help="candidate JSON output")
    mine.add_argument("--top", type=int, default=20, help="rows to print (default 20)")
    mine.set_defaults(handler=_cmd_mine_candidates)

    low = sub.add_parser(
        "low-words",
        help="Author sentences for active low-stability vocabulary word cards",
    )
    low.add_argument(
        "--words-deck", default=DEFAULT_WORDS_DECK, help=f"vocabulary deck (default {DEFAULT_WORDS_DECK})"
    )
    low.add_argument("--dictionary-dir", type=Path, default=DEFAULT_DICTIONARY, help="OpenRussian CSV directory")
    low.add_argument(
        "--max-interval",
        type=int,
        default=LOW_INTERVAL_DAYS,
        help=f"low cutoff in days (default {LOW_INTERVAL_DAYS})",
    )
    low.add_argument("--url", default=None, help="AnkiConnect base URL (default http://127.0.0.1:8765)")
    low.add_argument("--out", type=Path, default=Path("remedy/2026-11-15"), help="authored-set output directory")
    low.add_argument(
        "--selection",
        type=Path,
        default=None,
        help="selection manifest path (default <out>-selection.json)",
    )
    low.add_argument("--limit", type=int, default=0, help="author only the first N low words (0 = all)")
    low.add_argument("--chunk", type=int, default=100, help="sets per JSON file (default 100)")
    low.add_argument("--top", type=int, default=20, help="findings to print (default 20)")
    low.set_defaults(handler=_cmd_low_words)

    low_apply = sub.add_parser(
        "low-words-apply",
        help="Apply a low-stability batch and suspend its listening word cards",
    )
    low_apply.add_argument("dir", help="directory of authored low-word JSON files")
    low_apply.add_argument("--url", default=None, help="AnkiConnect base URL (default http://127.0.0.1:8765)")
    low_apply.add_argument("--dry-run", action="store_true", help="validate and print the plan, write nothing")
    low_apply.add_argument("--selection", type=Path, default=None, help="selection manifest (all low notes)")
    low_apply.add_argument("--model", default=MODEL, help=f"note type (default {MODEL})")
    low_apply.add_argument(
        "--words-deck", default=DEFAULT_WORDS_DECK, help=f"listening word deck (default {DEFAULT_WORDS_DECK})"
    )
    low_apply.add_argument(
        "--speaking-words-deck",
        default=SPEAKING_WORDS_DECK,
        help=f"speaking word deck (default {SPEAKING_WORDS_DECK})",
    )
    low_apply.add_argument(
        "--backup-dir",
        type=Path,
        default=Path(f"data/backups/{datetime.now(UTC).date().isoformat()}"),
        help="where .apkg backups go (default data/backups/<date>)",
    )
    low_apply.add_argument("--manifest", type=Path, default=None, help="applied-state record")
    low_apply.add_argument("--sync", action="store_true", help="request a normal AnkiWeb sync")
    low_apply.set_defaults(handler=_cmd_low_words_apply)

    author = sub.add_parser("mine-author", help="Author contrast sentences for mining candidates")
    author.add_argument("--candidates", type=Path, default=Path("data/mining-candidates.json"))
    author.add_argument("--dictionary-dir", type=Path, default=DEFAULT_DICTIONARY, help="OpenRussian CSV directory")
    author.add_argument(
        "--words-deck", default=DEFAULT_WORDS_DECK, help=f"vocabulary deck (default {DEFAULT_WORDS_DECK})"
    )
    author.add_argument("--url", default=None, help="AnkiConnect base URL (default http://127.0.0.1:8765)")
    author.add_argument("--out", type=Path, default=Path("mining/2026-11-15"), help="authored-set output directory")
    author.add_argument(
        "--classification", choices=["weak", "gap"], default=None, help="author only WEAK or only GAP"
    )
    author.add_argument("--limit", type=int, default=0, help="author only the first N candidates (0 = all)")
    author.add_argument("--chunk", type=int, default=100, help="sets per JSON file (default 100)")
    author.add_argument("--top", type=int, default=20, help="findings to print (default 20)")
    author.set_defaults(handler=_cmd_mine_author)

    mining_apply = sub.add_parser("mine-apply", help="Apply authored mining sets (dry-run first)")
    mining_apply.add_argument("dir", help="directory of authored mining-set JSON files")
    mining_apply.add_argument("--url", default=None, help="AnkiConnect base URL (default http://127.0.0.1:8765)")
    mining_apply.add_argument("--dry-run", action="store_true", help="validate and print the plan, write nothing")
    mining_apply.add_argument("--model", default="Russian Vocabulary", help="note type (default Russian Vocabulary)")
    mining_apply.add_argument("--words-deck", default=WORDS_DECK, help=f"listening word deck (default {WORDS_DECK})")
    mining_apply.add_argument(
        "--speaking-words-deck",
        default=SPEAKING_WORDS_DECK,
        help=f"speaking word deck (default {SPEAKING_WORDS_DECK})",
    )
    mining_apply.add_argument(
        "--backup-dir",
        type=Path,
        default=Path(f"data/backups/{datetime.now(UTC).date().isoformat()}"),
        help="where .apkg backups go (default data/backups/<date>)",
    )
    mining_apply.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="applied-state record (default data/applied/<batch-dir-name>-mining.json)",
    )
    mining_apply.add_argument("--sync", action="store_true", help="request a normal AnkiWeb sync after applying")
    mining_apply.set_defaults(handler=_cmd_mine_apply)

    templates = sub.add_parser("mine-templates", help="Update the mining sentence templates to top-level TTS")
    templates.add_argument("--url", default=None, help="AnkiConnect base URL (default http://127.0.0.1:8765)")
    templates.add_argument("--dry-run", action="store_true", help="print the templates, write nothing")
    templates.add_argument("--model", default="Russian Vocabulary", help="note type (default Russian Vocabulary)")
    templates.add_argument("--manifest", type=Path, default=None, help="applied-state record")
    templates.set_defaults(handler=_cmd_mine_templates)

    fix = sub.add_parser("mine-fix", help="Fill missing glosses and delete non-word notes")
    fix.add_argument("fixes", help="JSON with meanings/delete lists")
    fix.add_argument("--url", default=None, help="AnkiConnect base URL (default http://127.0.0.1:8765)")
    fix.add_argument("--dry-run", action="store_true", help="print the plan, write nothing")
    fix.add_argument("--words-deck", default=WORDS_DECK, help=f"vocabulary deck (default {WORDS_DECK})")
    fix.add_argument("--manifest", type=Path, default=None, help="applied-state record")
    fix.set_defaults(handler=_cmd_mine_fix)

    suspend = sub.add_parser(
        "mine-suspend",
        help="Suspend the listening word cards of the notes a mining batch amended",
    )
    suspend.add_argument(
        "--manifest",
        type=Path,
        default=Path("data/applied/2026-11-15-mining.json"),
        help="mining apply manifest whose updated notes get suspended",
    )
    suspend.add_argument("--url", default=None, help="AnkiConnect base URL (default http://127.0.0.1:8765)")
    suspend.add_argument("--dry-run", action="store_true", help="print the plan, write nothing")
    suspend.add_argument("--sync", action="store_true", help="request a normal AnkiWeb sync")
    suspend.add_argument(
        "--include-created",
        action="store_true",
        help="also suspend the word cards of the batch's new GAP notes",
    )
    suspend.add_argument("--words-deck", default=WORDS_DECK, help=f"vocabulary deck (default {WORDS_DECK})")
    suspend.add_argument(
        "--backup-dir",
        type=Path,
        default=Path(f"data/backups/{datetime.now(UTC).date().isoformat()}"),
        help="where .apkg backups go (default data/backups/<date>)",
    )
    suspend.add_argument("--out", type=Path, default=None, help="suspension manifest path")
    suspend.set_defaults(handler=_cmd_mine_suspend)

    dedupe = sub.add_parser(
        "mine-dedupe",
        help="Suspend new sentence cards whose text duplicates a preexisting mined card",
    )
    dedupe.add_argument(
        "--manifest",
        type=Path,
        default=Path("data/applied/2026-11-15-mining.json"),
        help="mining apply manifest to scan",
    )
    dedupe.add_argument("--url", default=None, help="AnkiConnect base URL (default http://127.0.0.1:8765)")
    dedupe.add_argument("--dry-run", action="store_true", help="print the plan, write nothing")
    dedupe.add_argument("--sync", action="store_true", help="request a normal AnkiWeb sync")
    dedupe.add_argument("--words-deck", default=WORDS_DECK, help=f"vocabulary deck (default {WORDS_DECK})")
    dedupe.add_argument(
        "--backup-dir",
        type=Path,
        default=Path(f"data/backups/{datetime.now(UTC).date().isoformat()}"),
        help="where .apkg backups go (default data/backups/<date>)",
    )
    dedupe.add_argument("--out", type=Path, default=None, help="dedupe manifest path")
    dedupe.set_defaults(handler=_cmd_mine_dedupe)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())