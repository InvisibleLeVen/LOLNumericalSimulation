"""Legal skill-build generation and static build scoring."""

from __future__ import annotations

import itertools
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from ..domain.combatant import CombatantState
from ..domain.models import (
    BASIC_SKILL_UNLOCK_LEVELS,
    ULTIMATE_SKILL_UNLOCK_LEVELS,
    AbilityDefinition,
    Build,
    ChampionDefinition,
)
from ..engine.effect_handlers import apply_scalings, rank_value

BASIC_KEYS = ("Q", "W", "E")
ALL_KEYS = ("Q", "W", "E", "R")
MAX_BASIC_RANK = 5
MAX_ULT_RANK = 3


def _max_basic_rank_at_level(level: int) -> int:
    return min(MAX_BASIC_RANK, (level + 1) // 2)


def _max_ult_rank_at_level(level: int) -> int:
    return sum(1 for unlock in ULTIMATE_SKILL_UNLOCK_LEVELS if level >= unlock)


def _rank_legal(key: str, rank: int, level: int) -> bool:
    if rank <= 0:
        return True
    if key == "R":
        return rank <= MAX_ULT_RANK and level >= ULTIMATE_SKILL_UNLOCK_LEVELS[rank - 1]
    return rank <= MAX_BASIC_RANK and level >= BASIC_SKILL_UNLOCK_LEVELS[rank - 1]


def _build_upgrade_path(ranks: Mapping[str, int], level: int) -> Tuple[Tuple[int, str], ...]:
    current = {key: 0 for key in ALL_KEYS}
    path: List[Tuple[int, str]] = []
    last_level = min(level, 18)
    for champion_level in range(1, last_level + 1):
        candidates: List[Tuple[int, int, str]] = []
        for order, key in enumerate(ALL_KEYS):
            target = int(ranks.get(key, 0))
            cur = current[key]
            if cur >= target:
                continue
            if not _rank_legal(key, cur + 1, champion_level):
                continue
            # Prefer the ability with the most ranks still missing, then the
            # canonical Q/W/E/R order.
            candidates.append((-(target - cur), order, key))
        if not candidates:
            raise ValueError(
                "no legal upgrade step at level %d for final ranks %r" % (champion_level, dict(ranks))
            )
        candidates.sort()
        key = candidates[0][2]
        current[key] += 1
        path.append((champion_level, key))
    for key in ALL_KEYS:
        if current[key] != int(ranks.get(key, 0)):
            raise ValueError("could not construct upgrade path for %r" % (dict(ranks),))
    return tuple(path)


def legal_builds(definition: ChampionDefinition, level: int) -> List[Build]:
    """Enumerate every legal final rank vector at ``level``.

    Skill points are exactly ``min(level, 18)``: one per level, capped by the
    rank limits.  Levels 19-20 keep the level-18 maximum and report the excess
    points as unspent.
    """
    if not 1 <= level <= 20:
        raise ValueError("level must be between 1 and 20")
    total_points = min(level, 18)
    max_basic = min(MAX_BASIC_RANK, _max_basic_rank_at_level(level))
    max_ult = _max_ult_rank_at_level(level)
    builds: List[Build] = []
    for ult_rank in range(0, max_ult + 1):
        remaining = total_points - ult_rank
        if remaining < 0 or remaining > 3 * MAX_BASIC_RANK:
            continue
        for q in range(0, max_basic + 1):
            for w in range(0, max_basic + 1):
                e = remaining - q - w
                if e < 0 or e > max_basic:
                    continue
                ranks = {"Q": q, "W": w, "E": e, "R": ult_rank}
                if not all(_rank_legal(key, rank, level) for key, rank in ranks.items()):
                    continue
                path = _build_upgrade_path(ranks, level)
                builds.append(
                    Build.from_dict(
                        ranks,
                        upgrade_path=path,
                        unspent_points=max(0, level - 18),
                    )
                )
    builds.sort(key=lambda b: (b.key(),))
    return builds


def _effect_static_value(effect: Mapping[str, Any], me: CombatantState, enemy: CombatantState, rank: int) -> float:
    etype = str(effect.get("type", ""))
    if etype == "damage":
        return max(0.0, apply_scalings(rank_value(effect.get("amount"), rank), effect.get("scaling", ()), me, enemy, rank))
    if etype == "periodic_damage":
        ticks = int(effect.get("ticks", 1))
        return max(0.0, apply_scalings(rank_value(effect.get("amount"), rank), effect.get("scaling", ()), me, enemy, rank)) * max(1, ticks)
    if etype == "heal":
        return 0.65 * max(0.0, apply_scalings(rank_value(effect.get("amount"), rank), effect.get("scaling", ()), me, enemy, rank))
    if etype == "shield":
        return 0.65 * max(0.0, apply_scalings(rank_value(effect.get("amount"), rank), effect.get("scaling", ()), me, enemy, rank))
    if etype == "empower_attack":
        value = max(0.0, apply_scalings(rank_value(effect.get("amount"), rank), effect.get("scaling", ()), me, enemy, rank))
        for status_effect in effect.get("on_hit_status", ()):
            value += _effect_static_value(status_effect, me, enemy, rank)
        return value
    if etype == "status":
        status_id = str(effect.get("status", ""))
        duration = float(rank_value(effect.get("duration_ms", 1000), rank)) / 1000.0
        if status_id in ("stun", "knockup", "silence"):
            return 50.0 * duration
        if status_id == "blind":
            return 35.0 * duration
        if status_id == "dodge_autos":
            return 40.0 * duration
        if status_id == "attack_speed_pct":
            return 20.0 * duration
        if status_id.endswith("_shred_pct"):
            return 20.0 * duration
        return 0.0
    if etype == "delayed":
        return sum(_effect_static_value(sub, me, enemy, rank) for sub in effect.get("effects", ()))
    if etype == "stat_buff":
        return 15.0 * max(1, len(effect.get("mods", ())))
    return 0.0


def ability_value(
    definition: ChampionDefinition,
    ability: AbilityDefinition,
    rank: int,
    me: CombatantState,
    enemy: CombatantState,
) -> float:
    """Rough per-cast value used only for ordering/pruning candidates."""
    if rank <= 0 or not ability.is_castable_at(rank):
        return 0.0
    total = 0.0
    for effect in ability.effects:
        total += _effect_static_value(effect, me, enemy, rank)
    seconds = (ability.cooldown_at(rank) + ability.cast_time_at(rank)) / 1000.0
    return total / max(0.5, seconds)


def build_score(definition: ChampionDefinition, build: Build, level: int) -> float:
    me = CombatantState.create("A", definition, level, build)
    enemy = CombatantState.create("B", definition, level, build)
    score = 0.0
    for key in ALL_KEYS:
        rank = build.rank_of(key)
        ability = definition.abilities.get(key)
        if ability is None or rank <= 0:
            continue
        score += ability_value(definition, ability, rank, me, enemy)
    # On-hit passive value (e.g. Teemo Toxic Shot, Darius bleed).
    passive = definition.passive or {}
    for effect in passive.get("effects", ()):
        if str(effect.get("trigger")) != "on_hit":
            continue
        rank_source = effect.get("rank_source")
        rank = build.rank_of(str(rank_source)) if rank_source else 0
        if rank_source and rank <= 0:
            continue
        score += 0.35 * _effect_static_value(effect, me, enemy, rank) * me.attack_speed()
    return score


def shortlist_builds(
    definition: ChampionDefinition,
    level: int,
    limit: int,
    diversify: bool = True,
) -> List[Build]:
    builds = legal_builds(definition, level)
    ranked = sorted(
        builds,
        key=lambda b: (-build_score(definition, b, level), b.key()),
    )
    if limit <= 0 or limit >= len(ranked):
        return ranked
    selected = list(ranked[:limit])
    if diversify:
        # Make sure each ability is represented by its highest-rank variant so
        # a long-cooldown ultimate or a defensive spell cannot be pruned by
        # the static heuristic alone.
        for key in ALL_KEYS:
            max_rank = max((b.rank_of(key) for b in builds), default=0)
            if max_rank <= 0:
                continue
            candidates = [b for b in ranked if b.rank_of(key) == max_rank]
            if candidates and candidates[0] not in selected:
                selected.append(candidates[0])
                if len(selected) >= limit + 4:
                    break
    return selected


def build_pair_score(
    def_a: ChampionDefinition,
    build_a: Build,
    def_b: ChampionDefinition,
    build_b: Build,
    level: int,
) -> float:
    return build_score(def_a, build_a, level) + build_score(def_b, build_b, level)
