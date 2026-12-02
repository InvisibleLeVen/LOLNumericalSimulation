"""Test fixtures and helpers."""

from __future__ import annotations

from typing import Any, Dict, Iterable, Mapping, Optional


def stat(base: float, growth: float = 0.0) -> Dict[str, Any]:
    return {"base": base, "growth": growth, "growth_formula": "lol_nonlinear_v1"}


def ability(
    key: str,
    effects: Iterable[Mapping[str, Any]],
    cooldown_ms: int = 5000,
    cost: float = 0.0,
    cast_time_ms: int = 1,
    max_rank: int = 5,
    active: bool = True,
    ai: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    unlock = [1, 3, 5, 7, 9][:max_rank] if key != "R" else [6, 11, 16][:max_rank]
    if key == "R":
        cd = [cooldown_ms, cooldown_ms, cooldown_ms][:max_rank]
    else:
        cd = [cooldown_ms] * max_rank
    return {
        "ability_id": key,
        "name": key,
        "description": "",
        "max_rank": max_rank,
        "unlock_levels": unlock,
        "cast_time_ms": cast_time_ms,
        "cooldown_ms": cd,
        "cost": [cost] * max_rank,
        "effects": list(effects),
        "ai": dict(ai or {}),
        "tags": [],
        "active": active,
    }


def champion(
    champion_id: str = "Test",
    hp: float = 1000.0,
    ad: float = 100.0,
    armor: float = 0.0,
    mr: float = 0.0,
    attack_speed: float = 1.0,
    attack_range: int = 175,
    combat_range_type: Optional[str] = None,
    gap_closer_abilities: Iterable[str] = (),
    level1_complete: bool = False,
    resource_type: str = "none",
    mana: float = 0.0,
    mana_regen: float = 0.0,
    hp_regen: float = 0.0,
    abilities: Optional[Mapping[str, Mapping[str, Any]]] = None,
    passive: Optional[Mapping[str, Any]] = None,
    coverage: str = "complete",
    handler: Optional[str] = None,
) -> Dict[str, Any]:
    abilities = abilities or {
        "Q": ability("Q", []),
        "W": ability("W", []),
        "E": ability("E", []),
        "R": ability("R", [], max_rank=3),
    }
    return {
        "patch": "test-patch",
        "champion_id": champion_id,
        "display_name": champion_id,
        "title": "",
        "schema_version": 1,
        "stats": {
            "health": stat(hp),
            "mana": stat(mana),
            "armor": stat(armor),
            "magic_resist": stat(mr),
            "attack_damage": stat(ad),
        },
        "resource": {
            "type": resource_type,
            "hp_regen_5s": stat(hp_regen),
            "resource_regen_5s": stat(mana_regen),
        },
        "attack": {
            "range": attack_range,
            "base_attack_speed": attack_speed,
            "attack_speed_growth_pct": 0.0,
            "attack_speed_ratio": attack_speed,
        },
        "passive": dict(passive or {"name": "None", "description": "", "effects": []}),
        "abilities": dict(abilities),
        "mechanics": {
            "handler": handler,
            "coverage": coverage,
            "level1_complete": level1_complete,
            "combat_range_type": combat_range_type or ("ranged" if attack_range > 300 else "melee"),
            "gap_closer_abilities": list(gap_closer_abilities),
            "notes": [],
        },
        "provenance": [{"field": "all", "source": "synthetic test fixture", "verified": True}],
    }


def damage_ability(
    key: str = "Q",
    amount: float = 100.0,
    damage_type: str = "true",
    cast_time_ms: int = 1,
    cooldown_ms: int = 1000,
    cost: float = 0.0,
) -> Dict[str, Any]:
    return ability(
        key,
        [{"type": "damage", "damage_type": damage_type, "amount": amount}],
        cooldown_ms=cooldown_ms,
        cost=cost,
        cast_time_ms=cast_time_ms,
    )
