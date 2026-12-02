"""Champion-specific mechanics that do not fit the generic effect vocabulary."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Mapping, Optional, Type

from ..domain.combatant import CombatantState

if TYPE_CHECKING:  # pragma: no cover
    from ...engine.simulator import BattleState


class ChampionHandler:
    """Hooks called by the simulator.  All methods are optional no-ops."""

    name = "base"

    def on_battle_start(self, sim: "BattleState", me: CombatantState, enemy: CombatantState) -> None:
        pass

    def on_attack_hit(
        self,
        sim: "BattleState",
        me: CombatantState,
        enemy: CombatantState,
        damage: Any,
        is_empowered: bool = False,
    ) -> None:
        pass

    def on_cast_start(
        self,
        sim: "BattleState",
        me: CombatantState,
        enemy: CombatantState,
        ability_key: str,
        rank: int,
    ) -> None:
        pass

    def on_ability_hit(
        self,
        sim: "BattleState",
        me: CombatantState,
        enemy: CombatantState,
        ability_key: str,
        rank: int,
    ) -> None:
        pass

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
        return amount

    def armor_penetration_pct(self, me: CombatantState) -> float:
        return 0.0

    def is_empowered_ability(self, me: CombatantState, ability_key: str, rank: int) -> bool:
        return False

    def empower_attack_multiplier(self, me: CombatantState, ability_key: str, rank: int) -> float:
        return 1.0

    def describe(self) -> Dict[str, Any]:
        return {"handler": self.name}


_REGISTRY: Dict[str, Type[ChampionHandler]] = {}
_INSTANCES: Dict[str, ChampionHandler] = {}


def register(name: str, cls: Type[ChampionHandler]) -> None:
    _REGISTRY[name] = cls


def get_handler(name: Optional[str]) -> Optional[ChampionHandler]:
    if not name:
        return None
    if name not in _REGISTRY:
        # Importing the package triggers module registration.
        from . import custom  # noqa: F401

    cls = _REGISTRY.get(name)
    if cls is None:
        raise KeyError("no champion handler registered as %r" % (name,))
    if name not in _INSTANCES:
        _INSTANCES[name] = cls()
    return _INSTANCES[name]
