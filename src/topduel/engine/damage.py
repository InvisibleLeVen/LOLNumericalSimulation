"""Damage mitigation for physical, magic and true damage.

League's negative-resistance branch is preserved so armour-reduction debuffs
cannot produce negative damage multipliers.
"""

from __future__ import annotations

from typing import Any, Dict


def resistance_multiplier(resistance: float) -> float:
    r = float(resistance)
    if r >= 0.0:
        return 100.0 / (100.0 + r)
    return max(0.0, 2.0 - 100.0 / (100.0 - r))


def mitigation_multiplier(damage_type: str, target_armor: float, target_mr: float) -> float:
    dtype = (damage_type or "physical").lower()
    if dtype == "physical":
        return resistance_multiplier(target_armor)
    if dtype == "magic":
        return resistance_multiplier(target_mr)
    if dtype == "true":
        return 1.0
    raise ValueError("unknown damage type: %r" % (damage_type,))


def damage_breakdown(amount: float, damage_type: str, armor: float, mr: float) -> Dict[str, Any]:
    multiplier = mitigation_multiplier(damage_type, armor, mr)
    return {
        "pre_mitigation": round(float(amount), 3),
        "damage_type": damage_type,
        "armor": round(armor, 3),
        "magic_resist": round(mr, 3),
        "mitigation_multiplier": round(multiplier, 6),
        "post_mitigation": round(float(amount) * multiplier, 3),
    }
