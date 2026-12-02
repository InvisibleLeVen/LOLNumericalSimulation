#!/usr/bin/env python3
"""Authoring script for hand-reviewed level-1 champion overrides.

The generated JSON is what the importer consumes; this file is kept alongside
it so the intent and compact values are reviewable.  Only champions whose
level-1 kit has been checked against the Meraki/Wiki descriptions belong here.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional


def dmg(dtype: str, flat: float = 0.0, **scalings: float) -> Dict[str, Any]:
    stat_map = {
        "ad": "attack_damage",
        "bad": "bonus_attack_damage",
        "ap": "ability_power",
        "max_hp": "max_health",
        "missing_hp": "missing_health",
        "target_max_hp": "target_max_health",
        "target_missing_hp": "target_missing_health",
        "bonus_health": "bonus_health",
        "armor": "armor",
    }
    scaling = [{"stat": stat_map[key], "ratio": value} for key, value in scalings.items()]
    return {"type": "damage", "damage_type": dtype, "amount": flat, "scaling": scaling}


def empower(
    dtype: str,
    flat: float = 0.0,
    duration_ms: int = 4500,
    charges: int = 1,
    on_hit_status: Optional[List[Dict[str, Any]]] = None,
    on_hit_effects: Optional[List[Dict[str, Any]]] = None,
    **scalings: float,
) -> Dict[str, Any]:
    effect = dmg(dtype, flat, **scalings)
    payload = {
        "type": "empower_attack",
        "duration_ms": duration_ms,
        "charges": charges,
        "damage_type": dtype,
        "amount": flat,
        "scaling": effect["scaling"],
    }
    if on_hit_status:
        payload["on_hit_status"] = on_hit_status
    if on_hit_effects:
        payload["on_hit_effects"] = on_hit_effects
    return payload


def st(status: str, duration_ms: int, **params: Any) -> Dict[str, Any]:
    return {"type": "status", "target": "enemy", "status": status, "duration_ms": duration_ms, "params": params}


def self_status(status: str, duration_ms: int, **params: Any) -> Dict[str, Any]:
    return {"type": "status", "target": "self", "status": status, "duration_ms": duration_ms, "params": params}


def shield(flat: float, duration_ms: int = 3000, **scalings: float) -> Dict[str, Any]:
    effect = dmg("true", flat, **scalings)
    return {
        "type": "shield",
        "target": "self",
        "amount": flat,
        "duration_ms": duration_ms,
        "scaling": effect["scaling"],
    }


def heal(flat: float, **scalings: float) -> Dict[str, Any]:
    effect = dmg("true", flat, **scalings)
    return {"type": "heal", "target": "self", "amount": flat, "scaling": effect["scaling"]}


def ability(
    effects: List[Dict[str, Any]],
    cast_time_ms: int = 250,
    tags: Optional[List[str]] = None,
    ai: Optional[Mapping[str, Any]] = None,
    active: bool = True,
    **extra: Any,
) -> Dict[str, Any]:
    payload = {
        "cast_time_ms": cast_time_ms,
        "tags": list(tags or ()),
        "ai": dict(ai or {}),
        "active": active,
        "effects": effects,
    }
    payload.update(extra)
    return payload


CHAMPIONS: Dict[str, Dict[str, Any]] = {
    "Rengar": {
        "coverage": "partial",
        "level1_complete": False,
        "combat_range_type": "melee",
        "gap_closer_abilities": [],
        "notes": [
            "Hand-reviewed level-1 Q/W/E values from Meraki/Wiki (rank 1).",
            "Ferocity empowerment is not modelled; at level 1 the fight is too short to reach four stacks in most cases.",
            "W grey-health healing is not modelled; it starts at zero and requires damage taken.",
        ],
        "passive": {"name": "Unseen Predator / Ferocity", "description": "Ferocity empowerment not modelled at level 1.", "effects": []},
        "abilities": {
            "Q": ability(
                [
                    empower("physical", 30, 3000, charges=2, ad=0.0),
                    self_status("attack_speed_pct", 3000, pct=40),
                ],
                cast_time_ms=1,
                tags=["empower"],
                ai={"priority": 3},
                cooldown_ms=[6000, 5500, 5000, 4500, 4000],
            ),
            "W": ability(
                [dmg("magic", 50, ap=0.8)],
                cast_time_ms=250,
                tags=["magic", "heal"],
                cooldown_ms=[16000, 14500, 13000, 11500, 10000],
            ),
            "E": ability(
                [dmg("physical", 55, bad=0.8), st("slow", 1750, pct=30)],
                cast_time_ms=250,
                tags=["physical", "slow"],
                cooldown_ms=[10000, 10000, 10000, 10000, 10000],
            ),
        },
    },
    "Vayne": {
        "coverage": "partial",
        "level1_complete": False,
        "combat_range_type": "ranged",
        "gap_closer_abilities": [],
        "handler": "vayne",
        "notes": [
            "Hand-reviewed level-1 Q/W/E values.",
            "Silver Bolts (W) is modelled by a handler; it triggers on every third basic attack when W is learned.",
            "Passive movement speed has no combat effect in the standstill model.",
            "Condemn wall stun is not modelled because there is no terrain.",
        ],
        "passive": {"name": "Night Hunter", "description": "Movement speed (no combat effect).", "effects": []},
        "abilities": {
            "Q": ability([empower("physical", 0, 3000, ad=0.75, ap=0.5)], cast_time_ms=250, tags=["empower", "dash"]),
            "W": ability([], cast_time_ms=0, active=False, tags=["passive"]),
            "E": ability([dmg("physical", 50, bad=0.5)], cast_time_ms=250, tags=["physical", "knockback"]),
        },
    },
    "Yasuo": {
        "coverage": "partial",
        "level1_complete": False,
        "combat_range_type": "melee",
        "gap_closer_abilities": ["E"],
        "notes": [
            "Hand-reviewed level-1 Q/W/E values.",
            "Sweeping Blade uses a 5s per-target cooldown, so it cannot be spammed every 0.5s on one target.",
            "Flow shield and Wind Wall projectile blocking are not modelled.",
        ],
        "passive": {"name": "Way of the Wanderer", "description": "Flow shield not modelled.", "effects": []},
        "abilities": {
            "Q": ability([dmg("physical", 20, ad=1.05)], cast_time_ms=250, tags=["physical"]),
            "W": ability([], cast_time_ms=0, active=False, tags=["defensive"]),
            "E": ability(
                [dmg("magic", 70, bad=0.2, ap=0.6)],
                cast_time_ms=100,
                tags=["magic", "dash"],
                per_target_cooldown_ms=5000,
            ),
        },
    },
    "Sejuani": {
        "coverage": "partial",
        "level1_complete": False,
        "combat_range_type": "melee",
        "gap_closer_abilities": ["Q"],
        "notes": [
            "Hand-reviewed level-1 Q/W/E values.",
            "Permafrost (E) requires four Frost stacks on the target; attacks and Winter's Wrath apply them.",
            "Icebreaker's frozen-mark damage is not modelled; Frost Armor is approximated as a start-of-battle resistance buff.",
        ],
        "passive": {
            "name": "Fury of the North",
            "description": "Frost Armor approximated as bonus resistances at battle start; attacks apply Frost when E is learned.",
            "effects": [
                {
                    "trigger": "on_battle_start",
                    "type": "stat_buff",
                    "target": "self",
                    "duration_ms": 60000,
                    "mods": [
                        {"stat": "armor", "flat": 10},
                        {"stat": "magic_resist", "flat": 10},
                    ],
                },
                {
                    "trigger": "on_hit",
                    "rank_source": "E",
                    "type": "status",
                    "target": "enemy",
                    "status": "frost",
                    "duration_ms": 5000,
                    "max_stacks": 4,
                    "stacking": "add_refresh",
                },
            ],
        },
        "abilities": {
            "Q": ability(
                [dmg("magic", 90, ap=0.6), st("stun", 500)],
                cast_time_ms=250,
                tags=["magic", "knockup", "dash"],
            ),
            "W": ability(
                [
                    dmg("physical", 10, ap=0.8, max_hp=0.12),
                    {
                        "type": "status",
                        "target": "enemy",
                        "status": "frost",
                        "duration_ms": 5000,
                        "max_stacks": 4,
                        "stacking": "add_refresh",
                    },
                ],
                cast_time_ms=250,
                tags=["physical", "frost"],
            ),
            "E": ability(
                [dmg("magic", 55, ap=0.6), st("stun", 1000)],
                cast_time_ms=250,
                tags=["magic", "stun"],
                requires_target_status="frost",
                requires_target_stacks=4,
                consumes_target_stacks=True,
            ),
        },
    },
    "Rumble": {
        "coverage": "partial",
        "level1_complete": False,
        "combat_range_type": "melee",
        "gap_closer_abilities": [],
        "notes": [
            "Hand-reviewed level-1 Q/W/E values.",
            "Flamespitter is modelled as 12 ticks over 3 seconds at the rank-1 per-tick values.",
            "Heat/Danger Zone/Overheat are not modelled.",
            "Electro Harpoon has two charges with a 6s recharge and a 0.5s static cooldown.",
        ],
        "passive": {"name": "Junkyard Titan", "description": "Heat/Overheat not modelled.", "effects": []},
        "abilities": {
            "Q": ability(
                [
                    {
                        "type": "periodic_damage",
                        "damage_type": "magic",
                        "amount": 5,
                        "scaling": [
                            {"stat": "ability_power", "ratio": 0.0917},
                            {"stat": "target_max_health", "ratio": 0.005},
                        ],
                        "interval_ms": 250,
                        "ticks": 12,
                    }
                ],
                cast_time_ms=250,
                tags=["magic", "aoe", "dot"],
            ),
            "W": ability([shield(25, 1500, ap=0.3, max_hp=0.04)], cast_time_ms=250, tags=["defensive", "shield"]),
            "E": ability(
                [dmg("magic", 55, ap=0.5), st("slow", 2000, pct=15)],
                cast_time_ms=250,
                tags=["magic"],
                max_charges=2,
                charge_recharge_ms=6000,
            ),
        },
    },
    "Trundle": {
        "coverage": "partial",
        "level1_complete": False,
        "combat_range_type": "melee",
        "gap_closer_abilities": [],
        "notes": [
            "Hand-reviewed level-1 Q/W/E values.",
            "Chomp grants Trundle 20 AD and reduces the target's AD by 10 for 5s after the empowered attack.",
            "Pillar slow has no combat effect in the standstill model; passive heal on minion death is irrelevant.",
        ],
        "passive": {"name": "King's Tribute", "description": "Heals on nearby enemy death (no minions).", "effects": []},
        "abilities": {
            "Q": ability(
                [
                    empower(
                        "physical",
                        10,
                        7000,
                        ad=0.15,
                        on_hit_effects=[
                            {
                                "type": "stat_buff",
                                "target": "self",
                                "duration_ms": 5000,
                                "mods": [{"stat": "attack_damage", "flat": 20}],
                            },
                            {
                                "type": "stat_buff",
                                "target": "enemy",
                                "duration_ms": 5000,
                                "mods": [{"stat": "attack_damage", "flat": -10}],
                            },
                        ],
                    )
                ],
                cast_time_ms=250,
                tags=["empower"],
            ),
            "W": ability([self_status("attack_speed_pct", 8000, pct=30)], cast_time_ms=250, tags=["buff"]),
            "E": ability([], cast_time_ms=0, active=False, tags=["utility"]),
        },
    },
}


def main() -> int:
    document = {
        "schema_version": 1,
        "patch": "15.24.1",
        "notes": [
            "Hand-reviewed level-1 overrides. Applied after the auto-generated draft.",
            "These champions still need full level 2-20 mechanics; level1_complete stays false until the pass is finished.",
        ],
        "champions": CHAMPIONS,
    }
    out = Path("data/curated/15.24.1/level1_manual.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("wrote %d hand-reviewed champions to %s" % (len(CHAMPIONS), out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
