"""Command-line interface.

Examples::

    bin/topduel duel --patch 15.24.1 --a Garen --b Darius --level 6
    bin/topduel matchups --patch 15.24.1 --level 1-20 --pool pilot --budget fast
    bin/topduel validate-data --patch 15.24.1
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from . import __version__
from .adapters.json_data import PatchRepository
from .adapters.sqlite_results import SqliteResultStore, write_jsonl
from .application.rank_by_level import aggregate_rankings, rankings_by_level
from .application.run_duel import CoverageError, run_duel
from .application.run_matchups import parse_levels, run_matchups, select_champions
from .domain.models import BUDGETS
from .validation.data_validation import validate_patch


def _repo(args: argparse.Namespace) -> PatchRepository:
    patch = args.patch or PatchRepository.latest_patch()
    return PatchRepository(patch)


def _store(args: argparse.Namespace) -> SqliteResultStore:
    return SqliteResultStore(Path(args.database))


def _pct(value: float) -> str:
    return "%.1f%%" % (100.0 * float(value))


def _print_duel(result: Dict[str, Any]) -> None:
    outcome = result["outcome"]
    a = result["champion_a"]
    b = result["champion_b"]
    print("Patch %s  data=%s  engine=%s" % (result["patch"], result["data_hash"][:16], result["engine_version"]))
    print("Level %d  budget=%s  rules_hash=%s" % (result["level"], result["budget"]["name"], result["rules_hash"][:12]))
    print("%s (%s) vs %s (%s)" % (a["id"], a["coverage"], b["id"], b["coverage"]))
    winner = outcome["winner_champion"] or "draw"
    print("Winner: %s  (%s, %.2fs)" % (winner, outcome["reason"], outcome["duration_ms"] / 1000.0))
    print(
        "HP: %s %.0f/%.0f (%s)  |  %s %.0f/%.0f (%s)"
        % (
            a["id"],
            outcome["hp_a"],
            outcome["max_hp_a"],
            _pct(outcome["hp_fraction_a"]),
            b["id"],
            outcome["hp_b"],
            outcome["max_hp_b"],
            _pct(outcome["hp_fraction_b"]),
        )
    )
    print("Build %s: %s  order=%s" % (a["id"], result["build_a"], result["policy_a"]["order"]))
    print("Build %s: %s  order=%s" % (b["id"], result["build_b"], result["policy_b"]["order"]))
    search = result["search"]
    symmetry = search.get("symmetry", {})
    simulations = symmetry.get("simulations_run_total", search["simulations_run"])
    print(
        "Search: %d simulations (both side assignments), %d build pairs, %d candidates/side, truncated=%s"
        % (
            simulations,
            search["build_pairs_evaluated"],
            search["build_candidates_a"],
            search["truncated"],
        )
    )
    orientation = result.get("reported_orientation", "forward")
    if orientation != "forward":
        print("Sides: %s assignment reported (both assignments searched)" % orientation)
    if result.get("log_path"):
        print("Log: %s" % result["log_path"])
    for note in result.get("notes", ()):  # type: ignore[arg-type]
        print("Note: %s" % note)


def _print_ranking(ranking: Iterable[Dict[str, Any]], title: str, limit: Optional[int] = None) -> None:
    rows = list(ranking)
    if limit is not None:
        rows = rows[:limit]
    print("\n" + title)
    print("%-4s %-18s %-12s %-6s %-8s %-8s %-8s" % ("rank", "champion", "coverage", "games", "W-L-D", "score", "avg HP"))
    for row in rows:
        print(
            "%-4d %-18s %-12s %-6d %-8s %-8.3f %-8.3f"
            % (
                row["rank"],
                row["display_name"],
                row["coverage"],
                row["games"],
                "%d-%d-%d" % (row["wins"], row["losses"], row["draws"]),
                row["score"],
                row["avg_hp_fraction"],
            )
        )


def cmd_duel(args: argparse.Namespace) -> int:
    repo = _repo(args)
    store = _store(args)
    try:
        result = run_duel(
            repo,
            args.a,
            args.b,
            args.level,
            budget=args.budget,
            allow_incomplete=args.allow_incomplete,
            capture_log=args.log_level != "none",
            log_detail=args.log_level,
            log_dir=Path(args.log_dir) if args.log_dir else None,
            store=store,
            use_cache=not args.no_cache,
        )
    except CoverageError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        _print_duel(result)
    store.close()
    return 0


def cmd_matchups(args: argparse.Namespace) -> int:
    repo = _repo(args)
    store = _store(args)
    levels = parse_levels(args.level)
    progress = (lambda message: print(message, file=sys.stderr)) if not args.quiet else None
    result = run_matchups(
        repo,
        levels,
        pool=args.pool,
        budget=args.budget,
        allow_incomplete=args.allow_incomplete,
        max_champions=args.max_champions,
        store=store,
        progress=progress,
    )
    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.jsonl:
        path = Path(args.jsonl)
        write_jsonl(path, result["results"])
    if args.html:
        from .web.report import render_report

        path = Path(args.html)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_report(result), encoding="utf-8")
        print("HTML report: %s" % path, file=sys.stderr)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(
            "Patch %s  pool=%s  levels=%s  budget=%s  champions=%d  matchups=%d"
            % (
                result["patch"],
                result["pool"],
                ",".join(str(level) for level in result["levels"]),
                result["budget"]["name"],
                len(result["champions"]),
                len(result["results"]),
            )
        )
        print("Coverage: %s" % json.dumps(result["coverage"], sort_keys=True))
        if result["excluded_champions"]:
            print(
                "Excluded %d stats_only champions (use --allow-incomplete to include): %s"
                % (len(result["excluded_champions"]), ", ".join(result["excluded_champions"][:12]))
            )
        for level, ranking in result["rankings_by_level"].items():
            _print_ranking(ranking, "Level %d" % level, limit=args.top)
        _print_ranking(result["overall_ranking"], "Overall (all selected levels)", limit=args.top)
        for note in result["notes"]:
            print("Note: %s" % note)
    store.close()
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    repo = _repo(args)
    report = validate_patch(repo)
    if args.json:
        print(json.dumps(report.as_dict(), indent=2, ensure_ascii=False))
    else:
        print("Patch %s: %d errors, %d warnings, %d notes" % (repo.patch, len(report.errors), len(report.warnings), len(report.info)))
        for issue in report.errors:
            print("ERROR [%s] %s%s" % (issue.code, issue.message, " (%s)" % issue.champion if issue.champion else ""))
        if args.verbose:
            for issue in report.warnings:
                print("WARN  [%s] %s%s" % (issue.code, issue.message, " (%s)" % issue.champion if issue.champion else ""))
            for issue in report.info:
                print("INFO  [%s] %s" % (issue.code, issue.message))
    return 0 if report.ok else 1


def cmd_rank(args: argparse.Namespace) -> int:
    store = _store(args)
    results = store.fetch(patch=args.patch or None, level=args.level)
    if not results:
        print("no stored results for the requested filters", file=sys.stderr)
        store.close()
        return 1
    entries = {}
    if args.patch:
        try:
            repo = PatchRepository(args.patch)
            entries = {entry["id"]: entry for entry in repo.roster_entries("all")}
        except FileNotFoundError:
            entries = {}
    per_level = rankings_by_level(results, entries)
    overall = aggregate_rankings(results, entries)
    if args.json:
        print(
            json.dumps(
                {
                    "results": len(results),
                    "rankings_by_level": per_level,
                    "overall_ranking": overall,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        for level, ranking in per_level.items():
            _print_ranking(ranking, "Level %d" % level, limit=args.top)
        _print_ranking(overall, "Overall", limit=args.top)
    store.close()
    return 0


def cmd_info(args: argparse.Namespace) -> int:
    repo = _repo(args)
    print("Patch: %s" % repo.patch)
    print("Data hash: %s" % repo.data_hash)
    print("Engine: %s" % repo.engine_version)
    print("Coverage: %s" % json.dumps(repo.coverage_summary(), sort_keys=True))
    entries = repo.roster_entries("pilot")
    if entries:
        print("Level-1 complete champions: %s" % ", ".join(entry["id"] for entry in entries))
    else:
        print("Level-1 complete champions: none (snapshot is a first-pass/approximate build)")
    print("Implemented champions: %d" % sum(1 for entry in repo.roster_entries("all") if entry.get("implemented")))
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    from .web.report import render_report

    source = Path(args.input)
    if not source.exists():
        print("error: input not found: %s" % source, file=sys.stderr)
        return 2
    batch = json.loads(source.read_text(encoding="utf-8"))
    output = Path(args.out or "results/report.html")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_report(batch), encoding="utf-8")
    print("HTML report: %s" % output)
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    from .adapters.importers.datadragon import main as import_main

    argv = [
        "--patch",
        args.patch,
        "--raw",
        args.raw,
        "--roster",
        args.roster,
        "--out",
        args.out,
    ]
    for curated in args.curated or ():
        argv.extend(["--curated", curated])
    if args.download:
        argv.append("--download")
    return import_main(argv)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="topduel",
        description="Deterministic League top-lane standstill duel simulator (pilot roster).",
    )
    parser.add_argument("--version", action="version", version="topduel %s" % __version__)
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--patch", default=None, help="patch snapshot, e.g. 15.24.1 (default: latest)")
        p.add_argument("--database", default="results/results.sqlite", help="SQLite result store")
        p.add_argument("--json", action="store_true", help="print JSON instead of a table")
        p.add_argument("--budget", choices=sorted(BUDGETS), default="normal", help="search budget")

    duel = sub.add_parser("duel", help="simulate one matchup")
    add_common(duel)
    duel.add_argument("--a", required=True, help="side A champion id")
    duel.add_argument("--b", required=True, help="side B champion id")
    duel.add_argument("--level", type=int, required=True, help="champion level 1-20")
    duel.add_argument("--allow-incomplete", action="store_true", help="allow stats_only champions")
    duel.add_argument("--log-level", choices=("full", "summary", "none"), default="full")
    duel.add_argument("--log-dir", default=None, help="directory for event logs")
    duel.add_argument("--out", default=None, help="write the result JSON here")
    duel.add_argument("--no-cache", action="store_true", help="ignore a stored result for this request")
    duel.set_defaults(func=cmd_duel)

    matchups = sub.add_parser("matchups", help="run a round robin and build leaderboards")
    add_common(matchups)
    matchups.add_argument("--level", default="1-20", help="levels, e.g. 6 or 1-20 or 6,9,11")
    matchups.add_argument("--pool", default="pilot", help="pilot, top, regular, occasional or all")
    matchups.add_argument("--allow-incomplete", action="store_true", help="include stats_only champions")
    matchups.add_argument("--max-champions", type=int, default=None, help="cap the champion pool")
    matchups.add_argument("--top", type=int, default=10, help="rows per leaderboard")
    matchups.add_argument("--out", default=None, help="write the full batch JSON here")
    matchups.add_argument("--jsonl", default=None, help="write matchup summaries as JSONL here")
    matchups.add_argument("--html", default=None, help="write a self-contained HTML report here")
    matchups.add_argument("--quiet", action="store_true", help="hide progress on stderr")
    matchups.set_defaults(func=cmd_matchups, budget="fast")

    validate = sub.add_parser("validate-data", help="validate a patch snapshot")
    validate.add_argument("--patch", default=None)
    validate.add_argument("--json", action="store_true")
    validate.add_argument("--verbose", action="store_true")
    validate.set_defaults(func=cmd_validate)

    rank = sub.add_parser("rank", help="print rankings from stored results")
    rank.add_argument("--patch", default=None)
    rank.add_argument("--database", default="results/results.sqlite")
    rank.add_argument("--level", type=int, default=None)
    rank.add_argument("--top", type=int, default=20)
    rank.add_argument("--json", action="store_true")
    rank.set_defaults(func=cmd_rank)

    info = sub.add_parser("info", help="print patch and coverage information")
    info.add_argument("--patch", default=None)
    info.set_defaults(func=cmd_info)

    report = sub.add_parser("report", help="render a static HTML report from a matchups JSON file")
    report.add_argument("--input", required=True, help="batch JSON produced by the matchups command")
    report.add_argument("--out", default="results/report.html", help="output HTML path")
    report.set_defaults(func=cmd_report)

    importer = sub.add_parser("import-data", help="import a pinned Data Dragon snapshot")
    importer.add_argument("--patch", required=True)
    importer.add_argument("--raw", required=True)
    importer.add_argument("--roster", required=True)
    importer.add_argument("--curated", action="append", default=None)
    importer.add_argument("--out", required=True)
    importer.add_argument("--download", action="store_true")
    importer.set_defaults(func=cmd_import)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
