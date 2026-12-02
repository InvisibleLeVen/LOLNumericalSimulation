"""Pure data objects describing a patched champion, a build and battle rules.

Definitions are immutable and patch-scoped.  Runtime battle state lives in
:mod:`topduel.domain.combatant` and is deliberately kept separate so the
search code can never mutate a champion definition.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

SCHEMA_VERSION = 1

#: The non-linear League stat-growth curve.  ``factor`` is multiplied by the
#: per-level growth value.  Levels 19 and 20 continue the same curve and are
#: flagged as extrapolated by callers.
GROWTH_FORMULA = "lol_nonlinear_v1"

#: Champion level at which each basic skill rank unlocks.
BASIC_SKILL_UNLOCK_LEVELS = (1, 3, 5, 7, 9)
ULTIMATE_SKILL_UNLOCK_LEVELS = (6, 11, 16)

STAT_KEYS = (
    "health",
    "mana",
    "armor",
    "magic_resist",
    "attack_damage",
)

COVERAGE_LEVELS = ("complete", "partial", "approximate", "stats_only", "not_implemented")


def growth_factor(level: int, formula: str = GROWTH_FORMULA) -> float:
    """Return the multiplier applied to a per-level growth value."""
    if formula != GROWTH_FORMULA:
        raise ValueError("unknown stat growth formula: %r" % (formula,))
    if level < 1:
        raise ValueError("level must be >= 1")
    if level == 1:
        return 0.0
    n = level - 1
    return n * (0.7025 + 0.0175 * n)


def growth_is_extrapolated(level: int) -> bool:
    return level > 18


@dataclass(frozen=True)
class StatGrowth:
    base: float
    growth: float
    formula: str = GROWTH_FORMULA

    def at_level(self, level: int) -> float:
        return float(self.base) + float(self.growth) * growth_factor(level, self.formula)


@dataclass(frozen=True)
class AbilityDefinition:
    key: str
    ability_id: str
    name: str
    description: str
    max_rank: int
    unlock_levels: Tuple[int, ...]
    cast_time_ms: int
    cooldown_ms: Tuple[int, ...]
    cost: Tuple[float, ...]
    effects: Tuple[Mapping[str, Any], ...] = ()
    ai: Mapping[str, Any] = field(default_factory=dict)
    tags: Tuple[str, ...] = ()
    active: bool = True
    #: Optional per-rank cast time in milliseconds (defaults to cast_time_ms).
    cast_time_by_rank_ms: Tuple[int, ...] = ()
    #: Minimum time before the same ability can hit the same target again.
    per_target_cooldown_ms: int = 0
    #: Optional target-status gate/consume (e.g. Sejuani Permafrost).
    requires_target_status: Optional[str] = None
    requires_target_stacks: int = 0
    consumes_target_stacks: bool = False
    #: Ammo/charge model (e.g. Rumble harpoons, Teemo shrooms).
    max_charges: int = 1
    charge_recharge_ms: int = 0

    def cooldown_at(self, rank: int) -> int:
        if rank <= 0 or not self.cooldown_ms:
            return 0
        idx = min(rank, len(self.cooldown_ms)) - 1
        return int(self.cooldown_ms[idx])

    def cost_at(self, rank: int) -> float:
        if rank <= 0 or not self.cost:
            return 0.0
        idx = min(rank, len(self.cost)) - 1
        return float(self.cost[idx])

    def cast_time_at(self, rank: int) -> int:
        if rank <= 0:
            return 0
        if self.cast_time_by_rank_ms:
            idx = min(rank, len(self.cast_time_by_rank_ms)) - 1
            return int(self.cast_time_by_rank_ms[idx])
        return int(self.cast_time_ms)

    def unlock_level_for_rank(self, rank: int) -> int:
        if rank <= 0:
            return 0
        idx = min(rank, len(self.unlock_levels)) - 1
        return int(self.unlock_levels[idx])

    def is_castable_at(self, rank: int) -> bool:
        return bool(self.active and rank > 0 and bool(self.effects))


@dataclass(frozen=True)
class ChampionDefinition:
    patch: str
    champion_id: str
    display_name: str
    title: str
    schema_version: int
    stats: Mapping[str, StatGrowth]
    resource_type: str
    hp_regen_5s: StatGrowth
    resource_regen_5s: StatGrowth
    attack_range: int
    base_attack_speed: float
    attack_speed_growth_pct: float
    attack_speed_ratio: float
    abilities: Mapping[str, AbilityDefinition]
    passive: Optional[Mapping[str, Any]]
    mechanics: Mapping[str, Any]
    provenance: Tuple[Mapping[str, Any], ...] = ()

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ChampionDefinition":
        stats = {
            name: StatGrowth(
                base=float(value["base"]),
                growth=float(value["growth"]),
                formula=str(value.get("growth_formula", GROWTH_FORMULA)),
            )
            for name, value in data["stats"].items()
        }
        resource = data.get("resource", {})
        attack = data.get("attack", {})
        abilities: Dict[str, AbilityDefinition] = {}
        for key, raw in data.get("abilities", {}).items():
            abilities[key] = AbilityDefinition(
                key=key,
                ability_id=str(raw.get("ability_id", key)),
                name=str(raw.get("name", key)),
                description=str(raw.get("description", "")),
                max_rank=int(raw.get("max_rank", 5)),
                unlock_levels=tuple(int(x) for x in raw.get("unlock_levels", (1, 3, 5, 7, 9))),
                cast_time_ms=int(raw.get("cast_time_ms", 250)),
                cooldown_ms=tuple(int(round(float(x))) for x in raw.get("cooldown_ms", ())),
                cost=tuple(float(x) for x in raw.get("cost", ())),
                effects=tuple(dict(x) for x in raw.get("effects", ())),
                ai=dict(raw.get("ai", {})),
                tags=tuple(str(x) for x in raw.get("tags", ())),
                active=bool(raw.get("active", True)),
                cast_time_by_rank_ms=tuple(int(x) for x in raw.get("cast_time_by_rank_ms", ())),
                per_target_cooldown_ms=int(raw.get("per_target_cooldown_ms", 0)),
                requires_target_status=raw.get("requires_target_status"),
                requires_target_stacks=int(raw.get("requires_target_stacks", 0)),
                consumes_target_stacks=bool(raw.get("consumes_target_stacks", False)),
                max_charges=int(raw.get("max_charges", 1)),
                charge_recharge_ms=int(raw.get("charge_recharge_ms", 0)),
            )
        return cls(
            patch=str(data["patch"]),
            champion_id=str(data["champion_id"]),
            display_name=str(data.get("display_name", data["champion_id"])),
            title=str(data.get("title", "")),
            schema_version=int(data.get("schema_version", SCHEMA_VERSION)),
            stats=stats,
            resource_type=str(resource.get("type", "none")),
            hp_regen_5s=StatGrowth(
                base=float(resource.get("hp_regen_5s", {}).get("base", 0.0)),
                growth=float(resource.get("hp_regen_5s", {}).get("growth", 0.0)),
            ),
            resource_regen_5s=StatGrowth(
                base=float(resource.get("resource_regen_5s", {}).get("base", 0.0)),
                growth=float(resource.get("resource_regen_5s", {}).get("growth", 0.0)),
            ),
            attack_range=int(attack.get("range", 0)),
            base_attack_speed=float(attack.get("base_attack_speed", 0.625)),
            attack_speed_growth_pct=float(attack.get("attack_speed_growth_pct", 0.0)),
            attack_speed_ratio=float(
                attack.get("attack_speed_ratio", attack.get("base_attack_speed", 0.625))
            ),
            abilities=abilities,
            passive=dict(data["passive"]) if data.get("passive") else None,
            mechanics=dict(data.get("mechanics", {})),
            provenance=tuple(dict(x) for x in data.get("provenance", ())),
        )

    def stat(self, name: str) -> StatGrowth:
        if name == "hp_regen_5s":
            return self.hp_regen_5s
        if name == "resource_regen_5s":
            return self.resource_regen_5s
        return self.stats[name]

    @property
    def coverage(self) -> str:
        return str(self.mechanics.get("coverage", "not_implemented"))

    @property
    def level1_complete(self) -> bool:
        return bool(self.mechanics.get("level1_complete", False))

    @property
    def combat_range_type(self) -> str:
        value = self.mechanics.get("combat_range_type")
        if value in ("melee", "ranged"):
            return str(value)
        return "ranged" if self.attack_range > 300 else "melee"

    @property
    def gap_closer_abilities(self) -> Tuple[str, ...]:
        return tuple(str(x) for x in self.mechanics.get("gap_closer_abilities", ()))

    @property
    def handler(self) -> Optional[str]:
        value = self.mechanics.get("handler")
        return str(value) if value else None

    @property
    def has_mechanics(self) -> bool:
        return self.coverage in ("complete", "partial", "approximate")

    def ability(self, key: str) -> AbilityDefinition:
        return self.abilities[key]

    def active_ability_keys(self) -> Tuple[str, ...]:
        return tuple(k for k in ("Q", "W", "E", "R") if k in self.abilities)


@dataclass(frozen=True)
class Build:
    """Final skill ranks for a champion at one level.

    The upgrade path is retained for replay and auditability, but the
    standstill simulation starts with the final ranks already learned.
    """

    ranks: Tuple[Tuple[str, int], ...]
    upgrade_path: Tuple[Tuple[int, str], ...] = ()
    unspent_points: int = 0

    @staticmethod
    def from_dict(ranks: Mapping[str, int], upgrade_path: Sequence[Tuple[int, str]] = (), unspent_points: int = 0) -> "Build":
        ordered = tuple((key, int(ranks.get(key, 0))) for key in ("Q", "W", "E", "R"))
        return Build(ordered, tuple(upgrade_path), int(unspent_points))

    def rank_of(self, key: str) -> int:
        for name, rank in self.ranks:
            if name == key:
                return rank
        return 0

    def as_dict(self) -> Dict[str, int]:
        return {key: rank for key, rank in self.ranks}

    def key(self) -> Tuple[Tuple[str, int], ...]:
        return self.ranks

    def total_points(self) -> int:
        return sum(rank for _, rank in self.ranks)


@dataclass(frozen=True)
class SearchBudget:
    name: str
    build_shortlist: int
    policy_iterations: int
    max_build_pairs: int = 0
    description: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "build_shortlist": self.build_shortlist,
            "policy_iterations": self.policy_iterations,
            "max_build_pairs": self.max_build_pairs,
            "description": self.description,
        }


BUDGETS: Dict[str, SearchBudget] = {
    "fast": SearchBudget(
        name="fast",
        build_shortlist=3,
        policy_iterations=0,
        description="3 builds per side, default priority policies, no joint refinement.",
    ),
    "normal": SearchBudget(
        name="normal",
        build_shortlist=5,
        policy_iterations=1,
        description="5 builds per side and one coordinate-descent policy pass.",
    ),
    "thorough": SearchBudget(
        name="thorough",
        build_shortlist=999,
        policy_iterations=3,
        max_build_pairs=64,
        description="All legal builds (up to 64 pairs) and three policy refinement passes.",
    ),
}


def get_budget(value: Any) -> SearchBudget:
    if isinstance(value, SearchBudget):
        return value
    key = str(value or "normal").lower()
    if key not in BUDGETS:
        raise ValueError("unknown search budget %r (choose from %s)" % (value, ", ".join(BUDGETS)))
    return BUDGETS[key]


@dataclass(frozen=True)
class SimulationRules:
    level: int
    max_duration_ms: int = 60000
    both_full_health: bool = True
    both_full_resource: bool = True
    auto_attack: bool = True
    always_in_range: bool = True
    all_abilities_hit: bool = True
    include_health_regen: bool = True
    melee_ranged_precombat: bool = True
    precombat_autos: int = 3
    precombat_gapcloser_autos: int = 1
    precombat_ability: bool = True
    level_19_20_mode: str = "role_quest_extrapolated"
    tie_rule: str = "higher_remaining_hp_fraction_then_draw"
    excluded_systems: Tuple[str, ...] = (
        "items",
        "runes",
        "summoner_spells",
        "minions",
        "turrets",
        "movement_and_positioning",
        "random_crit_and_dodge_rolls",
    )

    def __post_init__(self) -> None:
        if not 1 <= int(self.level) <= 20:
            raise ValueError("level must be between 1 and 20")
        if int(self.max_duration_ms) <= 0:
            raise ValueError("max_duration_ms must be positive")
        if int(self.precombat_autos) < 0 or int(self.precombat_gapcloser_autos) < 0:
            raise ValueError("precombat auto counts must be non-negative")

    def as_dict(self) -> Dict[str, Any]:
        return {
            "level": self.level,
            "max_duration_ms": self.max_duration_ms,
            "both_full_health": self.both_full_health,
            "both_full_resource": self.both_full_resource,
            "auto_attack": self.auto_attack,
            "always_in_range": self.always_in_range,
            "all_abilities_hit": self.all_abilities_hit,
            "include_health_regen": self.include_health_regen,
            "melee_ranged_precombat": self.melee_ranged_precombat,
            "precombat_autos": self.precombat_autos,
            "precombat_gapcloser_autos": self.precombat_gapcloser_autos,
            "precombat_ability": self.precombat_ability,
            "level_19_20_mode": self.level_19_20_mode,
            "tie_rule": self.tie_rule,
            "excluded_systems": list(self.excluded_systems),
        }

    def content_hash(self) -> str:
        payload = json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class DuelRequest:
    patch: str
    champion_a: str
    champion_b: str
    rules: SimulationRules
    budget: SearchBudget = field(default_factory=lambda: BUDGETS["normal"])
    log_level: str = "full"

    def __post_init__(self) -> None:
        if self.champion_a == self.champion_b:
            # Mirror matches are legal; this check only guards empty ids.
            pass
        if not self.champion_a or not self.champion_b:
            raise ValueError("both champion ids are required")

    def as_dict(self) -> Dict[str, Any]:
        return {
            "patch": self.patch,
            "champion_a": self.champion_a,
            "champion_b": self.champion_b,
            "rules": self.rules.as_dict(),
            "budget": self.budget.as_dict(),
            "log_level": self.log_level,
        }


@dataclass
class SearchInfo:
    budget: Mapping[str, Any]
    build_candidates_a: int = 0
    build_candidates_b: int = 0
    build_pairs_evaluated: int = 0
    simulations_run: int = 0
    cache_hits: int = 0
    policy_refinement_passes: int = 0
    truncated: bool = False

    def as_dict(self) -> Dict[str, Any]:
        return {
            "budget": dict(self.budget),
            "build_candidates_a": self.build_candidates_a,
            "build_candidates_b": self.build_candidates_b,
            "build_pairs_evaluated": self.build_pairs_evaluated,
            "simulations_run": self.simulations_run,
            "cache_hits": self.cache_hits,
            "policy_refinement_passes": self.policy_refinement_passes,
            "truncated": self.truncated,
        }
