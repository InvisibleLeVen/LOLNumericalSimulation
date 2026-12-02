"""Shen: Ki Barrier shield triggered by spell casts."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...domain.combatant import CombatantState
from ..handlers import ChampionHandler, register

if TYPE_CHECKING:  # pragma: no cover
    from ...engine.simulator import BattleState


class ShenHandler(ChampionHandler):
    name = "shen"

    def on_battle_start(self, sim: "BattleState", me: CombatantState, enemy: CombatantState) -> None:
        me.handler_state.setdefault("barrier_ready_at", 0)

    def on_cast_start(
        self,
        sim: "BattleState",
        me: CombatantState,
        enemy: CombatantState,
        ability_key: str,
        rank: int,
    ) -> None:
        if ability_key == "R":
            return
        if sim.now < int(me.handler_state.get("barrier_ready_at", 0)):
            return
        shield = 50.0 + 3.0 * me.level
        sim.apply_shield(me, shield, 3000, "Ki Barrier")
        me.handler_state["barrier_ready_at"] = sim.now + 10000


register("shen", ShenHandler)
