"""Single duel use case."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from ..adapters.json_data import PatchRepository
from ..adapters.sqlite_results import SqliteResultStore, utc_now, write_event_log
from ..domain.models import DuelRequest, SimulationRules, get_budget
from ..domain.scoring import BattleOutcome
from ..engine.simulator import create_battle
from ..optimizer.search import MatchupSearchResult, SimulationCache, search_matchup
from .dto import base_notes, champion_view, request_key as make_request_key, result_key


class CoverageError(ValueError):
    pass


def _champion_winner(result: MatchupSearchResult, first_id: str, second_id: str) -> Optional[str]:
    if result.outcome.winner == "A":
        return first_id
    if result.outcome.winner == "B":
        return second_id
    return None


def _winner_hp_fraction(result: MatchupSearchResult) -> float:
    return result.outcome.hp_fraction_a if result.outcome.winner == "A" else result.outcome.hp_fraction_b


def _swap_outcome(outcome: BattleOutcome) -> BattleOutcome:
    winner = {"A": "B", "B": "A"}.get(outcome.winner, "draw")
    reason_map = {"A_died": "B_died", "B_died": "A_died"}
    return BattleOutcome(
        winner=winner,
        duration_ms=outcome.duration_ms,
        hp_a=outcome.hp_b,
        hp_b=outcome.hp_a,
        max_hp_a=outcome.max_hp_b,
        max_hp_b=outcome.max_hp_a,
        resource_a=outcome.resource_b,
        resource_b=outcome.resource_a,
        reason=reason_map.get(outcome.reason, outcome.reason),
        events=outcome.events,
        ended_by_timeout=outcome.ended_by_timeout,
        log=list(outcome.log),
    )


def _split_outcome(forward: MatchupSearchResult, reverse: MatchupSearchResult) -> BattleOutcome:
    return BattleOutcome(
        winner="draw",
        duration_ms=int(round((forward.outcome.duration_ms + reverse.outcome.duration_ms) / 2.0)),
        hp_a=(forward.outcome.hp_a + reverse.outcome.hp_b) / 2.0,
        hp_b=(forward.outcome.hp_b + reverse.outcome.hp_a) / 2.0,
        max_hp_a=forward.outcome.max_hp_a,
        max_hp_b=forward.outcome.max_hp_b,
        resource_a=(forward.outcome.resource_a + reverse.outcome.resource_b) / 2.0,
        resource_b=(forward.outcome.resource_b + reverse.outcome.resource_a) / 2.0,
        reason="orientation_split",
        events=forward.outcome.events + reverse.outcome.events,
        ended_by_timeout=forward.outcome.ended_by_timeout and reverse.outcome.ended_by_timeout,
        log=[],
    )


def _orientation_summary(result: MatchupSearchResult, winner: Optional[str]) -> Dict[str, Any]:
    return {
        "winner": winner,
        "duration_ms": result.outcome.duration_ms,
        "hp_fraction_a": round(result.outcome.hp_fraction_a, 6),
        "hp_fraction_b": round(result.outcome.hp_fraction_b, 6),
        "build_a": result.build_a.as_dict(),
        "build_b": result.build_b.as_dict(),
        "policy_a": result.policy_a.as_dict(),
        "policy_b": result.policy_b.as_dict(),
    }


def _select_orientation(
    forward: MatchupSearchResult,
    reverse: MatchupSearchResult,
    champion_a: str,
    champion_b: str,
) -> Tuple[str, Optional[str]]:
    """Return (orientation, consensus winner champion).

    Both side assignments are searched.  If they agree on the winner, the more
    contested (smaller winner HP fraction) orientation is reported.  If they
    disagree, the result is a draw and flagged as an orientation split.  This
    removes the artifact where the last best-response mover looks stronger
    just because it moved last.
    """
    forward_winner = _champion_winner(forward, champion_a, champion_b)
    reverse_winner = _champion_winner(reverse, champion_b, champion_a)
    if forward_winner is None and reverse_winner is None:
        return "forward", None
    if forward_winner is None or reverse_winner is None or forward_winner != reverse_winner:
        return "split", None
    forward_fraction = _winner_hp_fraction(forward)
    reverse_fraction = _winner_hp_fraction(reverse)
    if forward_fraction <= reverse_fraction + 1e-9:
        return "forward", forward_winner
    return "reverse", reverse_winner


def _require_coverage(definition, allow_incomplete: bool) -> None:
    if definition.has_mechanics:
        return
    if allow_incomplete:
        return
    raise CoverageError(
        "%s has coverage %r. It has base stats and basic attacks only; "
        "run with --allow-incomplete to include it and mark the result as incomplete."
        % (definition.champion_id, definition.coverage)
    )


def run_duel(
    repo: PatchRepository,
    champion_a: str,
    champion_b: str,
    level: int,
    budget: Any = "normal",
    rules: Optional[SimulationRules] = None,
    allow_incomplete: bool = False,
    capture_log: bool = True,
    log_detail: str = "full",
    log_dir: Optional[Path] = None,
    store: Optional[SqliteResultStore] = None,
    use_cache: bool = True,
) -> Dict[str, Any]:
    rules = rules or repo.rules_for_level(level)
    if rules.level != level:
        raise ValueError("rules level %d does not match requested level %d" % (rules.level, level))
    definition_a = repo.get_champion(champion_a)
    definition_b = repo.get_champion(champion_b)
    _require_coverage(definition_a, allow_incomplete)
    _require_coverage(definition_b, allow_incomplete)

    budget_obj = get_budget(budget)
    request = DuelRequest(
        patch=repo.patch,
        champion_a=champion_a,
        champion_b=champion_b,
        rules=rules,
        budget=budget_obj,
        log_level="full" if capture_log else "none",
    )
    if log_detail not in ("full", "summary", "none"):
        raise ValueError("log_detail must be full, summary or none")
    req_key = make_request_key(request, repo.data_hash) + ":" + (log_detail if capture_log else "none")

    if store is not None and use_cache:
        cached = store.find_by_request(req_key)
        if cached is not None and (not capture_log or cached.get("log_path")):
            return cached

    cache = SimulationCache()
    forward: MatchupSearchResult = search_matchup(
        definition_a,
        definition_b,
        level,
        budget=budget_obj,
        rules=rules,
        cache=cache,
    )
    reverse: MatchupSearchResult = search_matchup(
        definition_b,
        definition_a,
        level,
        budget=budget_obj,
        rules=rules,
        cache=cache,
    )
    orientation, consensus_winner = _select_orientation(forward, reverse, champion_a, champion_b)

    if orientation == "forward":
        build_a = forward.build_a
        build_b = forward.build_b
        policy_a_obj = forward.policy_a
        policy_b_obj = forward.policy_b
        derived_outcome = forward.outcome
    elif orientation == "reverse":
        build_a = reverse.build_b
        build_b = reverse.build_a
        policy_a_obj = reverse.policy_b
        policy_b_obj = reverse.policy_a
        derived_outcome = _swap_outcome(reverse.outcome)
    else:
        build_a = forward.build_a
        build_b = forward.build_b
        policy_a_obj = forward.policy_a
        policy_b_obj = forward.policy_b
        derived_outcome = _split_outcome(forward, reverse)

    if capture_log and orientation != "split":
        battle = create_battle(
            request,
            definition_a,
            definition_b,
            build_a,
            build_b,
            log_level="full",
        )
        outcome = battle.run({"A": policy_a_obj, "B": policy_b_obj})
        events = outcome.log
    else:
        outcome = derived_outcome
        events = list(derived_outcome.log) if capture_log else []

    policy_a = policy_a_obj.as_dict()
    policy_b = policy_b_obj.as_dict()
    key = result_key(
        request,
        repo.data_hash,
        build_a.as_dict(),
        build_b.as_dict(),
        policy_a,
        policy_b,
    )
    log_path = None
    if capture_log and orientation != "split":
        if log_detail == "summary":
            allowed = {"battle_start", "cast_start", "cast_complete", "attack_miss", "battle_end"}
            events = [event for event in events if event.get("event") in allowed]
        directory = Path(log_dir) if log_dir is not None else repo.root / "results" / "logs"
        path = directory / ("%s.jsonl" % key[:20])
        write_event_log(
            path,
            {
                "cache_key": key,
                "request_key": req_key,
                "patch": repo.patch,
                "data_hash": repo.data_hash,
                "engine_version": repo.engine_version,
                "champion_a": champion_a,
                "champion_b": champion_b,
                "level": level,
                "rules": rules.as_dict(),
                "log_level": log_detail if log_detail in ("full", "summary") else "full",
                "reported_orientation": orientation,
            },
            events,
        )
        log_path = str(path)

    summary = outcome.summary()
    summary["winner_champion"] = (
        None if outcome.winner == "draw" else (champion_a if outcome.winner == "A" else champion_b)
    )
    notes = base_notes(definition_a, level) + base_notes(definition_b, level)
    if not definition_a.has_mechanics or not definition_b.has_mechanics:
        notes.append("Result includes at least one stats_only champion and is not suitable for official ranking.")
    if orientation == "split":
        notes.append(
            "The two side assignments disagreed on the winner, so the result is recorded as a draw "
            "with reason orientation_split. No single event log exists for this matchup."
        )
    elif orientation == "reverse":
        notes.append(
            "The more contested side assignment is reported with builds/policies mapped to the requested A/B sides."
        )

    search_info = forward.search_info.as_dict()
    search_info["truncated"] = bool(
        forward.search_info.truncated or reverse.search_info.truncated
    )
    search_info["symmetry"] = {
        "orientation": orientation,
        "consensus_winner": consensus_winner,
        "forward_winner": _champion_winner(forward, champion_a, champion_b),
        "reverse_winner": _champion_winner(reverse, champion_b, champion_a),
        "forward": _orientation_summary(forward, _champion_winner(forward, champion_a, champion_b)),
        "reverse": _orientation_summary(reverse, _champion_winner(reverse, champion_b, champion_a)),
        "simulations_run_total": forward.search_info.simulations_run + reverse.search_info.simulations_run,
    }

    result: Dict[str, Any] = {
        "patch": repo.patch,
        "data_hash": repo.data_hash,
        "engine_version": repo.engine_version,
        "rules": rules.as_dict(),
        "rules_hash": rules.content_hash(),
        "budget": budget_obj.as_dict(),
        "level": level,
        "champion_a": champion_view(definition_a),
        "champion_b": champion_view(definition_b),
        "outcome": summary,
        "winner": summary["winner"],
        "winner_champion": summary["winner_champion"],
        "reported_orientation": orientation,
        "build_a": build_a.as_dict(),
        "build_b": build_b.as_dict(),
        "upgrade_path_a": [list(step) for step in build_a.upgrade_path],
        "upgrade_path_b": [list(step) for step in build_b.upgrade_path],
        "unspent_points_a": build_a.unspent_points,
        "unspent_points_b": build_b.unspent_points,
        "policy_a": policy_a,
        "policy_b": policy_b,
        "search": search_info,
        "log_path": log_path,
        "log_level": log_detail if capture_log else "none",
        "cache_key": key,
        "request_key": req_key,
        "created_at": utc_now(),
        "notes": notes,
        "complete": bool(
            definition_a.coverage in ("complete", "partial")
            and definition_b.coverage in ("complete", "partial")
        ),
    }
    if store is not None:
        store.save(result)
    return result
