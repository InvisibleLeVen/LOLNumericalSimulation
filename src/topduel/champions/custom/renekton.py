"""Renekton: Fury generation, empowered basic abilities and Dominus."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Mapping

from ...domain.combatant import CombatantState
from ..handlers import ChampionHandler, register

if TYPE_CHECKING:  # pragma: no cover
    from ...engine.simulator import BattleState

EMPOWER_COST = 50.0
MAX_FURY = 100.0


class RenektonHandler(ChampionHandler):
    name = "renekton"

    def _set_fury(self, me: CombatantState, value: float) -> None:
        me.handler_state["fury"] = max(0.0, min(MAX_FURY, value))
        me.resource = me.handler_state["fury"]

    def on_battle_start(self, sim: "BattleState", me: CombatantState, enemy: CombatantState) -> None:
        me.handler_state.setdefault("fury", 0.0)
        me.handler_state.setdefault("empowered_key", None)
        self._set_fury(me, float(me.handler_state["fury"]))

    def on_attack_hit(
        self,
        sim: "BattleState",
        me: CombatantState,
        enemy: CombatantState,
        damage: Any,
        is_empowered: bool = False,
    ) -> None:
        self._set_fury(me, float(me.handler_state.get("fury", 0.0)) + 5.0)

    def on_cast_start(
        self,
        sim: "BattleState",
        me: CombatantState,
        enemy: CombatantState,
        ability_key: str,
        rank: int,
    ) -> None:
        me.handler_state["empowered_key"] = None
        fury = float(me.handler_state.get("fury", 0.0))
        if ability_key == "R":
            self._set_fury(me, fury + 20.0)
            return
        if ability_key in ("Q", "W", "E") and fury >= EMPOWER_COST:
            self._set_fury(me, fury - EMPOWER_COST)
            me.handler_state["empowered_key"] = ability_key
            sim.log("fury_empower", me.side, ability=ability_key, fury=me.handler_state["fury"])

    def on_ability_hit(
        self,
        sim: "BattleState",
        me: CombatantState,
        enemy: CombatantState,
        ability_key: str,
        rank: int,
    ) -> None:
        empowered = me.handler_state.get("empowered_key") == ability_key
        if ability_key != "R":
            self._set_fury(me, float(me.handler_state.get("fury", 0.0)) + 5.0)
        if not empowered:
            return
        if ability_key == "Q":
            # Empowered Cull the Meek heals extra and deals bonus damage.
            sim.apply_heal(me, me.max_hp * 0.06, source="Empowered Cull the Meek")
        elif ability_key in ("W", "E"):
            sim.apply_status(
                enemy,
                "armor_shred_pct",
                4000,
                me.side,
                params={"pct": 25.0 + 2.5 * (rank - 1)},
                max_stacks=1,
                stacking="refresh",
                source="Empowered %s" % ability_key,
            )

    def modify_ability_damage(
        self,
        sim: "BattleState",
        me: CombatantState,
        enemy: CombatantState,
        ability_key: str,
        rank: int,
        effect: Mapping[str, Any],
        damage_type: str,
        amount: float,
    ) -> float:
        if me.handler_state.get("empowered_key") == ability_key and ability_key in ("Q", "W", "E"):
            return amount * 1.5
        return amount

    def is_empowered_ability(self, me: CombatantState, ability_key: str, rank: int) -> bool:
        return me.handler_state.get("empowered_key") == ability_key

    def empower_attack_multiplier(self, me: CombatantState, ability_key: str, rank: int) -> float:
        return 1.5 if me.handler_state.get("empowered_key") == ability_key else 1.0


register("renekton", RenektonHandler)
