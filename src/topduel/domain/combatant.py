"""Combatant runtime state.

Only the simulator mutates these objects.  Search code receives copies, never
the live state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .effects import Shield, StatusEffect
from .models import Build, ChampionDefinition, growth_factor


def _sum_status_param(statuses: List[StatusEffect], key: str) -> float:
    total = 0.0
    for status in statuses:
        if not status.stacks:
            continue
        value = status.params.get(key)
        if isinstance(value, (int, float)):
            total += float(value) * status.stacks
    return total


def _status_stat_mods(statuses: List[StatusEffect]) -> Dict[str, Tuple[float, float]]:
    """Return ``{stat: (flat, percent)}`` contributed by active stat buffs."""
    mods: Dict[str, Tuple[float, float]] = {}
    for status in statuses:
        if not status.stacks:
            continue
        for mod in status.params.get("mods", ()):  # type: ignore[arg-type]
            stat = str(mod.get("stat"))
            flat = float(mod.get("flat", 0.0)) * status.stacks
            pct = float(mod.get("percent", 0.0)) * status.stacks
            old_flat, old_pct = mods.get(stat, (0.0, 0.0))
            mods[stat] = (old_flat + flat, old_pct + pct)
    return mods


@dataclass
class CombatantState:
    side: str
    definition: ChampionDefinition
    level: int
    build: Build
    hp: float = 0.0
    resource: float = 0.0
    statuses: List[StatusEffect] = field(default_factory=list)
    shields: List[Shield] = field(default_factory=list)
    cooldowns: Dict[str, int] = field(default_factory=dict)
    per_target_cooldowns: Dict[str, int] = field(default_factory=dict)
    ammo: Dict[str, int] = field(default_factory=dict)
    ammo_recharge_at: Dict[str, int] = field(default_factory=dict)
    casting_key: Optional[str] = None
    cast_complete_at: Optional[int] = None
    next_attack_at: Optional[int] = None
    #: Incremented whenever an attack is (re)scheduled; stale attack events
    #: carry an older token and are ignored.  This makes empowered auto-attack
    #: resets safe without removing events from the heap.
    attack_token: int = 0
    handler_state: Dict[str, Any] = field(default_factory=dict)
    last_damage_taken_at: Optional[int] = None

    # ----------------------------------------------------------- construction
    @classmethod
    def create(
        cls,
        side: str,
        definition: ChampionDefinition,
        level: int,
        build: Build,
        full_health: bool = True,
        full_resource: bool = True,
    ) -> "CombatantState":
        state = cls(side=side, definition=definition, level=level, build=build)
        state.hp = state.max_hp if full_health else 1.0
        state.resource = state.max_resource if full_resource else 0.0
        state.cooldowns = {key: 0 for key in build.as_dict()}
        state.per_target_cooldowns = {key: 0 for key in build.as_dict()}
        state.ammo = {
            key: max(1, ability.max_charges)
            for key, ability in definition.abilities.items()
        }
        return state

    # ------------------------------------------------------------- base stats
    def base_stat(self, name: str) -> float:
        if name == "max_health":
            name = "health"
        if name == "max_resource":
            return float(
                self.definition.stat("mana").at_level(self.level)
                if self.definition.resource_type in ("mana", "energy")
                else 0.0
            )
        if name == "attack_speed":
            growth = self.definition.attack_speed_growth_pct / 100.0
            return self.definition.base_attack_speed + (
                growth * growth_factor(self.level) * self.definition.attack_speed_ratio
            )
        if name == "armor":
            return self.definition.stat("armor").at_level(self.level)
        if name == "magic_resist":
            return self.definition.stat("magic_resist").at_level(self.level)
        return self.definition.stat(name).at_level(self.level)

    def stat(self, name: str) -> float:
        mods = _status_stat_mods(self.statuses)
        flat, pct = mods.get(name, (0.0, 0.0))
        value = self.base_stat(name) + flat
        value *= 1.0 + pct / 100.0
        return max(0.0, value)

    # ---------------------------------------------------------------- derived
    @property
    def max_hp(self) -> float:
        return max(1.0, self.stat("max_health"))

    @property
    def max_resource(self) -> float:
        if self.definition.resource_type in ("mana", "energy"):
            return max(0.0, self.definition.stat("mana").at_level(self.level))
        if self.definition.resource_type == "fury":
            return 100.0
        return 0.0

    @property
    def hp_fraction(self) -> float:
        return max(0.0, min(1.0, self.hp / self.max_hp)) if self.max_hp else 0.0

    @property
    def resource_fraction(self) -> float:
        return max(0.0, min(1.0, self.resource / self.max_resource)) if self.max_resource else 0.0

    @property
    def alive(self) -> bool:
        return self.hp > 0.0

    @property
    def stunned(self) -> bool:
        return any(s.status_id in ("stun", "knockup") and s.stacks > 0 for s in self.statuses)

    @property
    def silenced(self) -> bool:
        return any(s.status_id == "silence" and s.stacks > 0 for s in self.statuses)

    @property
    def blinded(self) -> bool:
        return any(s.status_id == "blind" and s.stacks > 0 for s in self.statuses)

    @property
    def dodging_autos(self) -> bool:
        return any(s.status_id == "dodge_autos" and s.stacks > 0 for s in self.statuses)

    @property
    def busy(self) -> bool:
        return self.casting_key is not None

    def can_auto_attack(self) -> bool:
        return self.alive and not self.stunned and not self.busy

    def can_cast(self) -> bool:
        return self.alive and not self.stunned and not self.silenced and not self.busy

    # ------------------------------------------------------------ API helpers
    def attack_speed(self) -> float:
        bonus_pct = _sum_status_param(
            [s for s in self.statuses if s.status_id == "attack_speed_pct"], "pct"
        )
        value = self.base_stat("attack_speed") * (1.0 + bonus_pct / 100.0)
        return max(0.2, value)

    def attack_interval_ms(self) -> int:
        return max(1, int(round(1000.0 / self.attack_speed())))

    def status_stacks(self, status_id: str) -> int:
        return sum(s.stacks for s in self.statuses if s.status_id == status_id and s.stacks > 0)

    def status_total_param(self, status_id: str, param: str) -> float:
        total = 0.0
        for s in self.statuses:
            if s.status_id != status_id or s.stacks <= 0:
                continue
            value = s.params.get(param)
            if isinstance(value, (int, float)):
                total += float(value) * s.stacks
        return total

    def armor_with_shred(self, attacker: "CombatantState") -> float:
        armor = self.stat("armor")
        # Armor shred is a debuff on the defender, so read the defender's
        # statuses.  Flat/% penetration belongs to the attacker and is applied
        # separately by the damage pipeline.
        shred = min(100.0, max(0.0, self.status_total_param("armor_shred_pct", "pct")))
        return armor * (1.0 - shred / 100.0)

    def magic_resist_with_shred(self, attacker: "CombatantState") -> float:
        mr = self.stat("magic_resist")
        shred = min(100.0, max(0.0, self.status_total_param("magic_resist_shred_pct", "pct")))
        return mr * (1.0 - shred / 100.0)

    # -------------------------------------------------------------- mutators
    def heal(self, amount: float) -> float:
        if amount <= 0 or not self.alive:
            return 0.0
        before = self.hp
        self.hp = min(self.max_hp, self.hp + float(amount))
        return self.hp - before

    def restore_resource(self, amount: float) -> float:
        if amount <= 0:
            return 0.0
        before = self.resource
        self.resource = min(self.max_resource, self.resource + float(amount))
        return self.resource - before

    def add_shield(self, amount: float, duration_ms: int, now_ms: int, source_side: str, shield_id: str) -> Shield:
        shield = Shield(
            shield_id=shield_id,
            amount=float(amount),
            expires_at_ms=now_ms + int(duration_ms),
            source_side=source_side,
        )
        self.shields.append(shield)
        return shield

    def absorb_with_shields(self, amount: float, now_ms: int) -> Tuple[float, float]:
        """Absorb damage with active shields, earliest expiry first.

        Returns ``(remaining_damage, absorbed)``.
        """
        remaining = float(amount)
        absorbed = 0.0
        self.shields = [s for s in self.shields if s.active_at(now_ms)]
        for shield in sorted(self.shields, key=lambda s: (s.expires_at_ms, s.shield_id)):
            if remaining <= 0:
                break
            used = min(shield.amount, remaining)
            shield.amount -= used
            remaining -= used
            absorbed += used
        self.shields = [s for s in self.shields if s.amount > 0.0]
        return remaining, absorbed

    def prune_statuses(self, now_ms: int) -> List[StatusEffect]:
        expired = [s for s in self.statuses if s.expired_at(now_ms)]
        if expired:
            self.statuses = [s for s in self.statuses if not s.expired_at(now_ms)]
        return expired

    def prune_shields(self, now_ms: int) -> List[Shield]:
        expired = [s for s in self.shields if not s.active_at(now_ms)]
        if expired:
            self.shields = [s for s in self.shields if s.active_at(now_ms)]
        return expired

    def describe_public(self) -> Dict[str, Any]:
        return {
            "side": self.side,
            "champion_id": self.definition.champion_id,
            "level": self.level,
            "hp": round(self.hp, 3),
            "max_hp": round(self.max_hp, 3),
            "resource": round(self.resource, 3),
            "max_resource": round(self.max_resource, 3),
            "attack_damage": round(self.stat("attack_damage"), 3),
            "armor": round(self.stat("armor"), 3),
            "magic_resist": round(self.stat("magic_resist"), 3),
            "attack_speed": round(self.attack_speed(), 4),
            "build": self.build.as_dict(),
            "cooldowns": dict(self.cooldowns),
            "statuses": [s.describe(0) for s in self.statuses],
        }
