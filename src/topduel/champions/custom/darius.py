"""Darius: armor penetration from Apprehend and Noxian Might."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Mapping

from ...domain.combatant import CombatantState
from ..handlers import ChampionHandler, register

if TYPE_CHECKING:  # pragma: no cover
    from ...engine.simulator import BattleState


class DariusHandler(ChampionHandler):
    name = "darius"

    def armor_penetration_pct(self, me: CombatantState) -> float:
        rank = me.build.rank_of("E")
        if rank <= 0:
            return 0.0
        return 15.0 + 5.0 * (rank - 1)

    def _maybe_trigger_noxian_might(
        self,
        sim: "BattleState",
        me: CombatantState,
        enemy: CombatantState,
    ) -> None:
        # Noxian Might triggers when the fifth stack is applied, not merely
        # while the target sits at five stacks.  Tracking the previous stack
        # count also lets expired stacks re-arm the trigger.
        current = enemy.status_stacks("bleed")
        previous = int(me.handler_state.get("last_bleed_stacks", 0))
        if current >= 5 and previous < 5:
            bonus_ad = 30.0 + (me.level - 1) * (200.0 / 17.0)
            sim.apply_status(
                me,
                "stat_buff:noxian_might",
                5000,
                me.side,
                params={"mods": [{"stat": "attack_damage", "flat": bonus_ad}]},
                max_stacks=1,
                stacking="refresh",
                source="Noxian Might",
            )
            sim.log("noxian_might", me.side, bonus_attack_damage=round(bonus_ad, 2))
        me.handler_state["last_bleed_stacks"] = current

    def on_attack_hit(
        self,
        sim: "BattleState",
        me: CombatantState,
        enemy: CombatantState,
        damage: Any,
        is_empowered: bool = False,
    ) -> None:
        self._maybe_trigger_noxian_might(sim, me, enemy)

    def on_ability_hit(
        self,
        sim: "BattleState",
        me: CombatantState,
        enemy: CombatantState,
        ability_key: str,
        rank: int,
    ) -> None:
        self._maybe_trigger_noxian_might(sim, me, enemy)


register("darius", DariusHandler)
