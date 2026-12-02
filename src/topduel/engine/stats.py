"""Level scaling and stat helpers shared by the engine and validators."""

from __future__ import annotations

from typing import Any, Dict, Mapping

from ..domain.combatant import CombatantState
from ..domain.models import growth_factor, growth_is_extrapolated


def scaling_note(level: int) -> Dict[str, Any]:
    if growth_is_extrapolated(level):
        return {
            "level": level,
            "extrapolated": True,
            "note": "levels 19-20 reuse the level-18 growth curve; patch data has no separate role-quest bonuses",
        }
    return {"level": level, "extrapolated": False}


def stat_bundle(state: CombatantState) -> Dict[str, float]:
    return {
        "level": state.level,
        "max_health": state.max_hp,
        "current_health": state.hp,
        "missing_health": state.max_hp - state.hp,
        "mana": state.resource,
        "max_mana": state.max_resource,
        "attack_damage": state.stat("attack_damage"),
        "ability_power": state.stat("ability_power") if "ability_power" in state.definition.stats else 0.0,
        "armor": state.stat("armor"),
        "magic_resist": state.stat("magic_resist"),
        "attack_speed": state.attack_speed(),
    }


def growth_at(level: int, growth: float) -> float:
    return float(growth) * growth_factor(level)


def describe_growth(level: int, growth: float) -> Mapping[str, Any]:
    return {
        "level": level,
        "growth_value": growth,
        "factor": growth_factor(level),
        "result": growth_at(level, growth),
    }
