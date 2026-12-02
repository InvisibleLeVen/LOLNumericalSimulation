"""Resource checks and regeneration."""

from __future__ import annotations

from typing import Any, Dict

from ..domain.combatant import CombatantState


def can_pay(state: CombatantState, cost: float) -> bool:
    if cost <= 0:
        return True
    if state.definition.resource_type == "health":
        return state.hp > cost
    if state.definition.resource_type in ("mana", "energy"):
        return state.resource + 1e-9 >= cost
    if state.definition.resource_type == "fury":
        # Fury abilities in the pilot roster cost no resource; empowered
        # variants are handled by the champion handler.
        return True
    return True


def pay(state: CombatantState, cost: float) -> float:
    if cost <= 0:
        return 0.0
    if state.definition.resource_type == "health":
        before = state.hp
        state.hp = max(1.0, state.hp - float(cost))
        return before - state.hp
    if state.definition.resource_type in ("mana", "energy"):
        before = state.resource
        state.resource = max(0.0, state.resource - float(cost))
        return before - state.resource
    return 0.0


def regen_tick(state: CombatantState) -> Dict[str, float]:
    """Apply one second of health/resource regeneration.

    DDragon exposes regeneration per 5 seconds, so one second restores
    one fifth of that value.
    """
    if not state.alive:
        return {"health": 0.0, "resource": 0.0}
    hp_regen = state.definition.hp_regen_5s.at_level(state.level) / 5.0
    healed = state.heal(hp_regen)
    resource_restored = 0.0
    if state.definition.resource_type in ("mana", "energy"):
        mana_regen = state.definition.resource_regen_5s.at_level(state.level) / 5.0
        resource_restored = state.restore_resource(mana_regen)
    return {"health": healed, "resource": resource_restored}
