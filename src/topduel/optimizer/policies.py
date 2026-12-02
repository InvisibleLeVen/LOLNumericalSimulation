"""Battle policies.

A policy is a priority order over the caster's available abilities.  At every
decision point the engine asks the policy for one ability; the policy returns
the first castable ability that satisfies its hold conditions, or ``None`` to
wait.  The order is the searchable part, which keeps the action space small
enough to evaluate exhaustively per build pair.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import permutations
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from ..domain.combatant import CombatantState
from ..domain.models import AbilityDefinition, Build, ChampionDefinition
from .builds import ALL_KEYS, ability_value


@dataclass(frozen=True)
class PriorityPolicy:
    order: Tuple[str, ...]
    execute_below: Tuple[Tuple[str, float], ...] = ()
    self_below: Tuple[Tuple[str, float], ...] = ()

    def choose(self, sim: Any, me: CombatantState, enemy: CombatantState) -> Optional[str]:
        if not me.can_cast():
            return None
        execute_map = dict(self.execute_below)
        self_map = dict(self.self_below)
        for key in self.order:
            if not sim.can_cast_ability(me, key):
                continue
            ability = me.definition.abilities[key]
            ai = ability.ai or {}
            threshold = execute_map.get(key, ai.get("execute_below_enemy_hp_pct"))
            if threshold is not None and enemy.hp_fraction > float(threshold):
                continue
            self_threshold = self_map.get(key, ai.get("hold_self_below_hp_pct"))
            if self_threshold is not None and me.hp_fraction > float(self_threshold):
                continue
            return key
        return None

    def key(self) -> Tuple[Any, ...]:
        return (self.order, self.execute_below, self.self_below)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "order": list(self.order),
            "execute_below": {k: v for k, v in self.execute_below},
            "self_below": {k: v for k, v in self.self_below},
        }


def active_ability_keys(definition: ChampionDefinition, build: Build) -> Tuple[str, ...]:
    return tuple(
        key
        for key in ALL_KEYS
        if key in definition.abilities
        and build.rank_of(key) > 0
        and definition.abilities[key].is_castable_at(build.rank_of(key))
    )


def default_policy(definition: ChampionDefinition, build: Build, level: int) -> PriorityPolicy:
    me = CombatantState.create("A", definition, level, build)
    enemy = CombatantState.create("B", definition, level, build)
    keys = list(active_ability_keys(definition, build))
    scored: List[Tuple[float, int, str]] = []
    for order, key in enumerate(keys):
        rank = build.rank_of(key)
        value = ability_value(definition, definition.abilities[key], rank, me, enemy)
        scored.append((-value, order, key))
    scored.sort()
    return PriorityPolicy(order=tuple(key for _, _, key in scored))


def policy_permutations(definition: ChampionDefinition, build: Build) -> List[PriorityPolicy]:
    keys = active_ability_keys(definition, build)
    if not keys:
        return [PriorityPolicy(order=())]
    seen = set()
    out: List[PriorityPolicy] = []
    for order in permutations(keys):
        if order in seen:
            continue
        seen.add(order)
        out.append(PriorityPolicy(order=tuple(order)))
    return out


def policies_for_build(definition: ChampionDefinition, build: Build, level: int) -> List[PriorityPolicy]:
    """Default order first, followed by all remaining permutations."""
    default = default_policy(definition, build, level)
    out = [default]
    seen = {default.order}
    for policy in policy_permutations(definition, build):
        if policy.order not in seen:
            seen.add(policy.order)
            out.append(policy)
    return out
