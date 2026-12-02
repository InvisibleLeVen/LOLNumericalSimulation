"""Batch matchup runner and per-level leaderboard construction."""

from __future__ import annotations

from itertools import combinations
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from ..adapters.json_data import PatchRepository
from ..adapters.sqlite_results import SqliteResultStore
from ..domain.models import get_budget
from .rank_by_level import overall_ranking, rankings_by_level
from .run_duel import run_duel


def parse_levels(spec: str) -> List[int]:
    levels: List[int] = []
    for part in str(spec).split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start, end = part.split("-", 1)
            levels.extend(range(int(start), int(end) + 1))
        else:
            levels.append(int(part))
    levels = sorted(set(levels))
    bad = [level for level in levels if level < 1 or level > 20]
    if bad:
        raise ValueError("levels must be between 1 and 20: %r" % (bad,))
    if not levels:
        raise ValueError("no levels selected")
    return levels


_POOL_TIERS = {
    "pilot": "pilot",
    "top": "top",
    "regular": "regular",
    "occasional": "occasional",
    "all": "all",
}


def select_champions(
    repo: PatchRepository,
    pool: str = "pilot",
    allow_incomplete: bool = False,
    max_champions: Optional[int] = None,
) -> Tuple[List[str], List[str]]:
    tier = _POOL_TIERS.get(str(pool).lower())
    if tier is None:
        raise ValueError("unknown pool %r (choose pilot, top, regular, occasional or all)" % (pool,))
    entries = repo.roster_entries(tier=tier)
    excluded: List[str] = []
    selected: List[str] = []
    for entry in entries:
        if not allow_incomplete and not entry.get("implemented"):
            excluded.append(entry["id"])
            continue
        selected.append(entry["id"])
    if max_champions is not None and max_champions > 0:
        selected = selected[:max_champions]
    if not selected:
        raise ValueError(
            "no champions selected; use --allow-incomplete to include stats_only champions"
        )
    return selected, excluded


def run_matchups(
    repo: PatchRepository,
    levels: Sequence[int],
    pool: str = "pilot",
    budget: Any = "fast",
    allow_incomplete: bool = False,
    max_champions: Optional[int] = None,
    store: Optional[SqliteResultStore] = None,
    progress: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    champions, excluded = select_champions(repo, pool=pool, allow_incomplete=allow_incomplete, max_champions=max_champions)
    budget_obj = get_budget(budget)
    entries_by_id = {entry["id"]: entry for entry in repo.roster_entries("all")}
    results: List[Dict[str, Any]] = []
    pair_count = len(champions) * (len(champions) - 1) // 2
    total = pair_count * len(levels)
    done = 0
    for level in levels:
        rules = repo.rules_for_level(level)
        for champion_a, champion_b in combinations(champions, 2):
            result = run_duel(
                repo,
                champion_a,
                champion_b,
                level,
                budget=budget_obj,
                rules=rules,
                allow_incomplete=allow_incomplete,
                capture_log=False,
                store=store,
                use_cache=True,
            )
            results.append(result)
            done += 1
            if progress is not None and (done % 25 == 0 or done == total):
                progress("  %d/%d matchups (level %d, %s vs %s)" % (done, total, level, champion_a, champion_b))

    per_level = rankings_by_level(results, entries_by_id)
    overall = overall_ranking(results, entries_by_id)
    notes = [
        "Rankings are theoretical standstill results, not ranked win rates.",
        "A draw counts as half a win for the leaderboard.",
        "All results record patch, data hash, rules, budget and coverage.",
    ]
    if excluded:
        notes.append(
            "%d roster champions were excluded because they are stats_only; use --allow-incomplete to include them."
            % len(excluded)
        )
    return {
        "patch": repo.patch,
        "data_hash": repo.data_hash,
        "engine_version": repo.engine_version,
        "pool": pool,
        "levels": list(levels),
        "budget": budget_obj.as_dict(),
        "champions": champions,
        "excluded_champions": excluded,
        "coverage": repo.coverage_summary(),
        "results": results,
        "rankings_by_level": per_level,
        "overall_ranking": overall,
        "notes": notes,
    }
