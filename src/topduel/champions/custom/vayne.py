"""Vayne: Silver Bolts third-hit true damage."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ...domain.combatant import CombatantState
from ..handlers import ChampionHandler, register

if TYPE_CHECKING:  # pragma: no cover
    from ...engine.simulator import BattleState


class VayneHandler(ChampionHandler):
    name = "vayne"

    def on_battle_start(self, sim: "BattleState", me: CombatantState, enemy: CombatantState) -> None:
        me.handler_state.setdefault("silver_stacks", 0)

    def on_attack_hit(
        self,
        sim: "BattleState",
        me: CombatantState,
        enemy: CombatantState,
        damage: Any,
        is_empowered: bool = False,
    ) -> None:
        rank = me.build.rank_of("W")
        if rank <= 0:
            return
        stacks = int(me.handler_state.get("silver_stacks", 0)) + 1
        if stacks < 3:
            me.handler_state["silver_stacks"] = stacks
            return
        me.handler_state["silver_stacks"] = 0
        amount = max(enemy.max_hp * 0.06, 50.0)
        sim.apply_damage(me, enemy, amount, "true", source="Silver Bolts")


register("vayne", VayneHandler)
