#!/usr/bin/env python3
"""Generate a first-pass level-1 mechanics overlay from Meraki/Wiki data.

This is an authoring tool, not runtime code.  It extracts rank-1 values and
common effect patterns (damage, heal, shield, CC, attack-speed buffs, dashes)
from the local Meraki snapshot.  Every generated champion is marked
``coverage: approximate`` and ``level1_complete: false`` until reviewed by a
human.  Complex passives are intentionally left as notes rather than guessed.

Usage::

    python3 tools/generate_level1_overlay.py \
        --patch 15.24.1 \
        --meraki-dir data/raw/meraki/15.9 \
        --roster data/patches/15.24.1/top_roster.json \
        --exclude data/curated/15.24.1/pilot_champions.json \
        --out data/curated/15.24.1/level1_auto.json
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

DAMAGE_TYPES = {
    "PHYSICAL_DAMAGE": "physical",
    "MAGIC_DAMAGE": "magic",
    "TRUE_DAMAGE": "true",
    "MIXED_DAMAGE": "physical",
}

STATUS_DEFAULTS = [
    ("stun", r"\bstun", 1000),
    ("stun", r"knock(?:s|ed)?\s*up|airborne|knockup", 1000),
    ("stun", r"suppress", 1000),
    ("stun", r"\bfear", 1000),
    ("stun", r"\bcharm", 1000),
    ("stun", r"\btaunt", 1000),
    ("stun", r"\bsleep", 1000),
    ("silence", r"\bsilence", 1500),
    ("blind", r"\bblind", 2000),
    ("root", r"\broot|\bsnare|immobiliz", 1200),
    ("slow", r"\bslow", 2000),
]

GAP_CLOSER_RE = re.compile(r"\b(dash|leap|leaps|leapt|charge|charges|blink|lunges|surges)\b", re.I)
DURATION_RE = re.compile(r"(?:for|over|lasting for|within)\s+([\d.]+)\s*seconds?", re.I)


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def first_value(modifier: Mapping[str, Any]) -> Tuple[Optional[float], str]:
    values = modifier.get("values") or []
    units = modifier.get("units") or []
    if not values:
        return None, ""
    return float(values[0]), str(units[0] if units else "")


def _scaling_for_unit(value: float, unit: str) -> Optional[Dict[str, Any]]:
    u = unit.strip().lower().replace("  ", " ")
    if u == "":
        return None
    if u in ("% ad", "% of ad", "% attack damage"):
        return {"stat": "attack_damage", "ratio": value / 100.0}
    if u in ("% bonus ad", "% of bonus ad", "% bonus attack damage"):
        return {"stat": "bonus_attack_damage", "ratio": value / 100.0}
    if u in ("% ap", "% of ap", "% ability power"):
        return {"stat": "ability_power", "ratio": value / 100.0}
    if "target" in u and "maximum health" in u:
        return {"stat": "target_max_health", "ratio": value / 100.0}
    if "target" in u and "current health" in u:
        return {"stat": "target_current_health", "ratio": value / 100.0}
    if "target" in u and "missing health" in u:
        return {"stat": "target_missing_health", "ratio": value / 100.0}
    if "bonus health" in u:
        return {"stat": "bonus_health", "ratio": value / 100.0}
    if "missing health" in u:
        return {"stat": "missing_health", "ratio": value / 100.0}
    if "maximum health" in u or "max health" in u:
        return {"stat": "max_health", "ratio": value / 100.0}
    if u in ("% armor", "% of armor"):
        return {"stat": "armor", "ratio": value / 100.0}
    if u in ("% magic resistance", "% of magic resistance"):
        return {"stat": "magic_resist", "ratio": value / 100.0}
    return None


def ranked_effect_amount(
    attribute: Mapping[str, Any],
    note: List[str],
) -> Tuple[float, List[Dict[str, Any]]]:
    flat = 0.0
    scalings: List[Dict[str, Any]] = []
    for modifier in attribute.get("modifiers", ()):
        value, unit = first_value(modifier)
        if value is None:
            continue
        if unit.strip() == "":
            flat += value
            continue
        scaling = _scaling_for_unit(value, unit)
        if scaling is None:
            note.append("unmapped unit %r in %s" % (unit, attribute.get("attribute")))
            continue
        scalings.append(scaling)
    return flat, scalings


def pick_attribute(leveling: Iterable[Mapping[str, Any]], words: Tuple[str, ...]) -> Optional[Mapping[str, Any]]:
    candidates = []
    for entry in leveling:
        name = str(entry.get("attribute", "")).lower()
        if all(re.search(r"\b%s\b" % re.escape(word), name) for word in words):
            candidates.append(entry)
    if not candidates:
        return None
    # Prefer exact/simple damage names over reduced/minion/monster variants.
    for entry in candidates:
        name = str(entry.get("attribute", "")).lower()
        if not any(bad in name for bad in ("reduced", "minion", "monster", "maximum", "max ")):
            return entry
    return candidates[0]


def duration_from_description(description: str, default_ms: int) -> int:
    match = DURATION_RE.search(description or "")
    if match:
        try:
            return int(round(float(match.group(1)) * 1000))
        except ValueError:
            pass
    return default_ms


def cc_effects(description: str, note: List[str]) -> List[Dict[str, Any]]:
    effects: List[Dict[str, Any]] = []
    seen = set()
    for status, pattern, default_ms in STATUS_DEFAULTS:
        if not re.search(pattern, description or "", re.I):
            continue
        if status in seen:
            continue
        seen.add(status)
        if status in ("slow", "root"):
            note.append("%s not modelled in standstill" % status)
            continue
        effects.append(
            {
                "type": "status",
                "target": "enemy",
                "status": status,
                "duration_ms": duration_from_description(description, default_ms),
            }
        )
    return effects


def passive_effects(passive: Mapping[str, Any], note: List[str]) -> List[Dict[str, Any]]:
    effects: List[Dict[str, Any]] = []
    descriptions = " ".join(
        str(effect.get("description", "")) for effect in passive.get("effects", ())
    )
    dtype = DAMAGE_TYPES.get(str(passive.get("damageType")), "magic")
    # Simple on-hit percentage of target maximum health (Gwen, etc.).
    pct = re.search(r"([\d.]+)\s*%\s*\(\s*\+\s*[\d.]+% per 100 AP\s*\)\s*of the target's maximum health", descriptions, re.I)
    if pct and "on-hit" in descriptions.lower():
        effects.append(
            {
                "trigger": "on_hit",
                "type": "damage",
                "target": "enemy",
                "damage_type": dtype,
                "amount": float(pct.group(1)),
                "scaling": [{"stat": "target_max_health", "ratio": float(pct.group(1)) / 100.0}],
            }
        )
        note.append("passive on-hit max-health damage auto-extracted; verify")
        return effects
    # Flat on-hit magic damage with level scaling (Warwick, etc.).
    flat = re.search(r"deals\s+([\d.]+)\s*(?::|–|-)\s*[\d.]+\s*\(based on level\).*?on-hit", descriptions, re.I)
    if flat and "on-hit" in descriptions.lower():
        effects.append(
            {
                "trigger": "on_hit",
                "type": "damage",
                "target": "enemy",
                "damage_type": dtype,
                "amount": float(flat.group(1)),
            }
        )
        note.append("passive on-hit flat damage auto-extracted; verify")
        return effects
    if descriptions:
        note.append("passive needs manual review")
    return effects


def ability_from_meraki(
    key: str,
    ability: Mapping[str, Any],
    note: List[str],
) -> Dict[str, Any]:
    effects_list = ability.get("effects") or [{}]
    active_effect = None
    for entry in effects_list:
        if "active:" in str(entry.get("description", "")).lower():
            active_effect = entry
            break
    if active_effect is None:
        non_passive = [
            entry
            for entry in effects_list
            if not str(entry.get("description", "")).strip().lower().startswith("passive")
        ]
        active_effect = non_passive[0] if non_passive else None
    if active_effect is None:
        note.append("%s has no active effect at rank 1" % key)
        return {"cast_time_ms": 0, "tags": [], "active": False, "effects": []}

    description = str(active_effect.get("description", ""))
    leveling = active_effect.get("leveling") or []
    damage_attr = pick_attribute(leveling, ("damage",))
    heal_attr = pick_attribute(leveling, ("heal",))
    shield_attr = pick_attribute(leveling, ("shield",))
    as_attr = pick_attribute(leveling, ("attack", "speed"))
    armor_shred_attr = pick_attribute(leveling, ("armor", "reduction"))

    effects: List[Dict[str, Any]] = []
    damage_type = DAMAGE_TYPES.get(str(ability.get("damageType")), "physical")
    if damage_attr is not None:
        flat, scalings = ranked_effect_amount(damage_attr, note)
        attr_name = str(damage_attr.get("attribute", "")).lower()
        empower = (
            "on-hit" in attr_name
            or "on attack" in attr_name
            or bool(re.search(r"next (?:basic )?attack|empowers? (?:his|her) next", description, re.I))
        )
        if flat or scalings:
            if empower:
                effects.append(
                    {
                        "type": "empower_attack",
                        "duration_ms": duration_from_description(description, 4500),
                        "damage_type": damage_type,
                        "amount": flat,
                        "scaling": scalings,
                    }
                )
                note.append("%s modelled as an empowered next attack" % key)
            else:
                effects.append(
                    {
                        "type": "damage",
                        "damage_type": damage_type,
                        "amount": flat,
                        "scaling": scalings,
                    }
                )
            note.append("%s damage from Meraki attribute %r" % (key, damage_attr.get("attribute")))

    if heal_attr is not None:
        flat, scalings = ranked_effect_amount(heal_attr, note)
        if flat or scalings:
            effects.append(
                {
                    "type": "heal",
                    "target": "self",
                    "amount": flat,
                    "scaling": scalings,
                }
            )

    if shield_attr is not None:
        flat, scalings = ranked_effect_amount(shield_attr, note)
        if flat or scalings:
            effects.append(
                {
                    "type": "shield",
                    "target": "self",
                    "amount": flat,
                    "scaling": scalings,
                    "duration_ms": duration_from_description(description, 3000),
                }
            )

    if as_attr is not None:
        modifier = (as_attr.get("modifiers") or [{}])[0]
        value, unit = first_value(modifier)
        if value is not None and "%" in unit:
            effects.append(
                {
                    "type": "status",
                    "target": "self",
                    "status": "attack_speed_pct",
                    "duration_ms": duration_from_description(description, 5000),
                    "params": {"pct": value},
                }
            )

    if armor_shred_attr is not None:
        modifier = (armor_shred_attr.get("modifiers") or [{}])[0]
        value, unit = first_value(modifier)
        if value is not None and "%" in unit:
            effects.append(
                {
                    "type": "status",
                    "target": "enemy",
                    "status": "armor_shred_pct",
                    "duration_ms": duration_from_description(description, 4000),
                    "params": {"pct": value},
                }
            )

    effects.extend(cc_effects(description, note))

    # De-duplicate identical status effects (same status/duration).
    deduped: List[Dict[str, Any]] = []
    seen = set()
    for effect in effects:
        marker = (effect.get("type"), effect.get("status"), effect.get("duration_ms"))
        if marker in seen:
            continue
        seen.add(marker)
        deduped.append(effect)

    combat_effective = any(
        effect.get("type") in ("damage", "heal", "shield", "empower_attack")
        or (effect.get("type") == "status" and effect.get("status") in ("stun", "silence", "blind", "attack_speed_pct", "armor_shred_pct"))
        for effect in deduped
    )
    return {
        "cast_time_ms": 250,
        "tags": [],
        "active": combat_effective and bool(deduped),
        "effects": deduped,
    }


def build_overlay(
    patch: str,
    meraki_dir: Path,
    roster_path: Path,
    exclude_ids: Iterable[str],
    out_path: Path,
) -> Dict[str, Any]:
    roster = load_json(roster_path)
    ids = [
        entry["id"]
        for tier in ("regular", "occasional")
        for entry in roster.get("tiers", {}).get(tier, ())
    ]
    excluded = set(exclude_ids)
    champions: Dict[str, Any] = {}
    for champion_id in ids:
        if champion_id in excluded:
            continue
        path = meraki_dir / ("%s.json" % champion_id)
        if not path.exists():
            raise FileNotFoundError("Meraki file missing for %s: %s" % (champion_id, path))
        data = load_json(path)
        abilities = data.get("abilities") or {}
        notes: List[str] = ["Auto-generated first-pass level-1 data from Meraki/Wiki; requires hand review."]
        champion = {
            "coverage": "approximate",
            "level1_complete": False,
            "combat_range_type": "ranged" if data.get("attackType") == "RANGED" else "melee",
            "gap_closer_abilities": [],
            "notes": notes,
            "passive": {
                "name": (abilities.get("P") or [{}])[0].get("name", "Passive") if abilities.get("P") else "Passive",
                "description": "",
                "effects": [],
            },
            "abilities": {},
        }
        if abilities.get("P"):
            passive = abilities["P"][0]
            descriptions = " ".join(str(e.get("description", "")) for e in passive.get("effects", ()))
            champion["passive"]["description"] = descriptions[:1000]
            champion["passive"]["effects"] = passive_effects(passive, notes)
        for key in ("Q", "W", "E"):
            raw = abilities.get(key)
            if not raw:
                champion["abilities"][key] = {"active": False, "cast_time_ms": 0, "effects": []}
                continue
            ability = raw[0] if isinstance(raw, list) else raw
            overlay = ability_from_meraki(key, ability, notes)
            description = " ".join(
                str(e.get("description", "")) for e in ability.get("effects", ())
            )
            if GAP_CLOSER_RE.search(description) and champion["combat_range_type"] == "melee":
                champion["gap_closer_abilities"].append(key)
                notes.append("%s is treated as a gap closer (auto-detected)" % key)
            champion["abilities"][key] = overlay
        champions[champion_id] = champion

    document = {
        "schema_version": 1,
        "patch": patch,
        "notes": [
            "FIRST-PASS AUTO-GENERATED OVERLAY. Not hand-verified.",
            "Values use Meraki's latest structured snapshot (15.9.x) and must be diffed against 15.24.1 before publication.",
            "Passives that require state machines are marked in per-champion notes and not guessed.",
        ],
        "champions": champions,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as handle:
        json.dump(document, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    return document


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--patch", required=True)
    parser.add_argument("--meraki-dir", required=True)
    parser.add_argument("--roster", required=True)
    parser.add_argument("--exclude", action="append", default=[])
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    excluded: List[str] = []
    for path in args.exclude:
        document = load_json(Path(path))
        excluded.extend(document.get("champions", {}).keys())
    document = build_overlay(
        patch=args.patch,
        meraki_dir=Path(args.meraki_dir),
        roster_path=Path(args.roster),
        exclude_ids=excluded,
        out_path=Path(args.out),
    )
    print("wrote %d auto champions to %s" % (len(document["champions"]), args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
