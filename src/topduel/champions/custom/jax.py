"""Jax: Relentless Assault attack-speed stacks and Grandmaster-at-Arms third hit."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ...domain.combatant import CombatantState
from ..handlers import ChampionHandler, register

if TYPE_CHECKING:  # pragma: no cover
    from ...engine.simulator import BattleState


def _passive_as_pct(level: int) -> float:
    # Breakpoints: 3.5% at 1, +1% every three levels, capped at 8.5%.
    idx = min(5, max(0, (level - 1) // 3))
    return 3.5 + 1.0 * idx


class JaxHandler(ChampionHandler):
    name = "jax"

    def on_battle_start(self, sim: "BattleState", me: CombatantState, enemy: CombatantState) -> None:
        me.handler_state.setdefault("attacks", 0)

    def on_attack_hit(
        self,
        sim: "BattleState",
        me: CombatantState,
        enemy: CombatantState,
        damage: Any,
        is_empowered: bool = False,
    ) -> None:
        me.handler_state["attacks"] = int(me.handler_state.get("attacks", 0)) + 1
        pct = _passive_as_pct(me.level)
        sim.apply_status(
            me,
            "attack_speed_pct",
            2500,
            me.side,
            params={"pct": pct},
            max_stacks=8,
            stacking="add_refresh",
            source="Relentless Assault",
        )
        r_rank = me.build.rank_of("R")
        if r_rank > 0 and me.handler_state["attacks"] % 3 == 0:
            base = [100.0, 150.0, 200.0][min(r_rank, 3) - 1]
            sim.apply_damage(me, enemy, base, "magic", source="R passive (Grandmaster-at-Arms)")


register("jax", JaxHandler)
