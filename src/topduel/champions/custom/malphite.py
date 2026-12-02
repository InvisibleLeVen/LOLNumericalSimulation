"""Malphite: Granite Shield at battle start."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...domain.combatant import CombatantState
from ..handlers import ChampionHandler, register

if TYPE_CHECKING:  # pragma: no cover
    from ...engine.simulator import BattleState


class MalphiteHandler(ChampionHandler):
    name = "malphite"

    def on_battle_start(self, sim: "BattleState", me: CombatantState, enemy: CombatantState) -> None:
        sim.apply_shield(me, me.max_hp * 0.10, sim.rules.max_duration_ms + 1000, "Granite Shield")


register("malphite", MalphiteHandler)
