"""Leaderboard aggregation from matchup results."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


def _empty_stat() -> Dict[str, Any]:
    return {"games": 0, "wins": 0, "losses": 0, "draws": 0, "hp_fraction_sum": 0.0}


def _add_side(stat: Dict[str, Any], outcome: Mapping[str, Any], side: str) -> None:
    stat["games"] += 1
    if outcome["winner"] == "draw":
        stat["draws"] += 1
        stat["hp_fraction_sum"] += 0.5
    elif outcome["winner"] == side:
        stat["wins"] += 1
        stat["hp_fraction_sum"] += float(outcome.get("hp_fraction_%s" % side.lower(), 0.0))
    else:
        stat["losses"] += 1
        stat["hp_fraction_sum"] += float(outcome.get("hp_fraction_%s" % side.lower(), 0.0))


def aggregate_rankings(
    results: Iterable[Mapping[str, Any]],
    entries_by_id: Optional[Mapping[str, Mapping[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    stats: Dict[str, Dict[str, Any]] = {}
    entries_by_id = entries_by_id or {}
    for result in results:
        outcome = result["outcome"]
        for side, key in (("A", "champion_a"), ("B", "champion_b")):
            champion_id = result[key]["id"]
            stat = stats.setdefault(champion_id, _empty_stat())
            stat["champion_id"] = champion_id
            stat["display_name"] = result[key].get("display_name", champion_id)
            stat["coverage"] = result[key].get("coverage", "unknown")
            entry = entries_by_id.get(champion_id, {})
            stat["tier"] = entry.get("tier", "unknown")
            _add_side(stat, outcome, side)

    ranked: List[Dict[str, Any]] = []
    for champion_id, stat in stats.items():
        games = max(1, int(stat["games"]))
        wins = int(stat["wins"])
        losses = int(stat["losses"])
        draws = int(stat["draws"])
        stat["win_rate"] = (wins + 0.5 * draws) / games
        stat["raw_win_rate"] = wins / games
        stat["avg_hp_fraction"] = stat["hp_fraction_sum"] / games
        stat["score"] = stat["win_rate"]
        ranked.append(stat)
    ranked.sort(
        key=lambda s: (
            -float(s["score"]),
            -float(s["avg_hp_fraction"]),
            str(s["champion_id"]),
        )
    )
    for index, stat in enumerate(ranked, start=1):
        stat["rank"] = index
    return ranked


def rankings_by_level(
    results: Iterable[Mapping[str, Any]],
    entries_by_id: Optional[Mapping[str, Mapping[str, Any]]] = None,
) -> Dict[int, List[Dict[str, Any]]]:
    grouped: Dict[int, List[Mapping[str, Any]]] = {}
    for result in results:
        grouped.setdefault(int(result["level"]), []).append(result)
    return {level: aggregate_rankings(level_results, entries_by_id) for level, level_results in sorted(grouped.items())}


def overall_ranking(
    results: Iterable[Mapping[str, Any]],
    entries_by_id: Optional[Mapping[str, Mapping[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    return aggregate_rankings(results, entries_by_id)


def head_to_head(
    results: Iterable[Mapping[str, Any]],
    level: Optional[int] = None,
) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """Return ``{champion: {opponent: {wins, losses, draws, hp_fraction}}}``."""
    matrix: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for result in results:
        if level is not None and int(result["level"]) != int(level):
            continue
        outcome = result["outcome"]
        a = result["champion_a"]["id"]
        b = result["champion_b"]["id"]
        for side, champ, opponent in (("A", a, b), ("B", b, a)):
            cell = matrix.setdefault(champ, {}).setdefault(
                opponent, {"wins": 0, "losses": 0, "draws": 0, "hp_fraction": 0.0, "games": 0}
            )
            cell["games"] += 1
            if outcome["winner"] == "draw":
                cell["draws"] += 1
            elif outcome["winner"] == side:
                cell["wins"] += 1
            else:
                cell["losses"] += 1
            cell["hp_fraction"] += float(outcome.get("hp_fraction_%s" % side.lower(), 0.0))
    for champ, opponents in matrix.items():
        for opponent, cell in opponents.items():
            cell["hp_fraction"] = cell["hp_fraction"] / max(1, cell["games"])
    return matrix
