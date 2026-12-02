"""Data-driven effect execution.

The executor is intentionally closed: effects are a fixed vocabulary and no
data file can execute arbitrary code.  Champion-specific behaviour that cannot
be expressed here lives in ``topduel.champions.custom`` and is reached through
handler hooks.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Iterable, List, Mapping, Optional, Sequence

from ..domain.combatant import CombatantState
from ..domain.events import PHASE_DELAYED, PHASE_STATUS_TICK

if TYPE_CHECKING:  # pragma: no cover
    from .simulator import BattleState


SUPPORTED_EFFECTS = {
    "damage",
    "heal",
    "shield",
    "status",
    "empower_attack",
    "periodic_damage",
    "delayed",
    "stat_buff",
    "resource",
    "cooldown_reset",
}

#: Effects that default to the caster when no target is supplied.  Damage,
#: status and periodic-damage effects default to the enemy.
SELF_TARGET_EFFECTS = {
    "heal",
    "shield",
    "empower_attack",
    "stat_buff",
    "resource",
    "cooldown_reset",
}


def rank_value(value: Any, rank: int) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (list, tuple)):
        if not value:
            return 0.0
        idx = max(0, min(max(1, rank) - 1, len(value) - 1))
        return float(value[idx])
    return float(value)


def _scaling_stat(name: str, me: CombatantState, enemy: CombatantState, entry: Mapping[str, Any]) -> float:
    if name == "level":
        return float(me.level)
    if name == "attack_damage":
        return me.stat("attack_damage")
    if name == "bonus_attack_damage":
        base_ad = me.definition.stat("attack_damage").at_level(me.level)
        return max(0.0, me.stat("attack_damage") - base_ad)
    if name == "ability_power":
        # No items/runes in v1, so champions have no innate AP.
        return 0.0
    if name == "max_health":
        return me.max_hp
    if name == "current_health":
        return me.hp
    if name == "missing_health":
        return max(0.0, me.max_hp - me.hp)
    if name == "missing_health_fraction":
        return 1.0 - me.hp_fraction
    if name == "bonus_health":
        base_hp = me.definition.stat("health").at_level(me.level)
        return max(0.0, me.max_hp - base_hp)
    if name == "armor":
        return me.stat("armor")
    if name == "magic_resist":
        return me.stat("magic_resist")
    if name == "target_max_health":
        return enemy.max_hp
    if name == "target_current_health":
        return enemy.hp
    if name == "target_missing_health":
        return max(0.0, enemy.max_hp - enemy.hp)
    if name == "target_missing_health_fraction":
        return 1.0 - enemy.hp_fraction
    if name == "target_status_stacks":
        status_id = str(entry.get("status", ""))
        return float(enemy.status_stacks(status_id))
    if name == "target_armor":
        return enemy.stat("armor")
    if name == "target_magic_resist":
        return enemy.stat("magic_resist")
    raise ValueError("unknown scaling stat %r" % (name,))


def apply_scalings(base: float, scalings: Sequence[Mapping[str, Any]], me: CombatantState, enemy: CombatantState, rank: int) -> float:
    total = float(base)
    for entry in scalings or ():
        ratio = entry.get("ratio", 0.0)
        if isinstance(ratio, (list, tuple)):
            ratio = rank_value(ratio, rank)
        stat = str(entry.get("stat", ""))
        value = _scaling_stat(stat, me, enemy, entry)
        mode = str(entry.get("mode", "add"))
        if mode == "multiply":
            total *= 1.0 + value * float(ratio)
        elif mode == "percent_of_base":
            total += base * value * float(ratio)
        else:
            total += value * float(ratio)
    return max(0.0, total)


def effect_amount(effect: Mapping[str, Any], me: CombatantState, enemy: CombatantState, rank: int) -> float:
    base = rank_value(effect.get("amount"), rank)
    return apply_scalings(base, effect.get("scaling", ()), me, enemy, rank)


def _dot_payload(
    effect: Mapping[str, Any],
    me: CombatantState,
    enemy: CombatantState,
    rank: int,
    duration_ms: int,
) -> Optional[Dict[str, Any]]:
    spec = effect.get("dot")
    if not spec:
        return None
    interval = int(spec.get("tick_interval_ms", 1000))
    interval = max(1, interval)
    ticks = int(spec.get("ticks", max(1, duration_ms // interval)))
    ticks = max(1, ticks)
    total_per_stack = apply_scalings(
        rank_value(spec.get("amount"), rank),
        spec.get("scaling", ()),
        me,
        enemy,
        rank,
    )
    return {
        "damage_type": str(spec.get("damage_type", "physical")),
        "per_stack_amount": total_per_stack / float(ticks),
        "ticks": ticks,
        "tick_interval_ms": interval,
        "source": str(effect.get("name", effect.get("status", "dot"))),
    }


def _ranked(value: Any, rank: int) -> Any:
    """Resolve list-valued fields that vary by ability rank."""
    if isinstance(value, (list, tuple)):
        return rank_value(value, rank)
    return value


def _ranked_mapping(mapping: Mapping[str, Any], rank: int) -> Dict[str, Any]:
    resolved: Dict[str, Any] = {}
    for key, value in mapping.items():
        resolved[key] = _ranked(value, rank)
    return resolved


def execute_effects(
    sim: "BattleState",
    effects: Iterable[Mapping[str, Any]],
    me: CombatantState,
    enemy: CombatantState,
    ability_key: str,
    rank: int,
    source_label: str,
) -> None:
    for effect in effects:
        execute_effect(sim, effect, me, enemy, ability_key, rank, source_label)


def execute_effect(
    sim: "BattleState",
    effect: Mapping[str, Any],
    me: CombatantState,
    enemy: CombatantState,
    ability_key: str,
    rank: int,
    source_label: str,
) -> None:
    etype = str(effect.get("type", ""))
    if etype not in SUPPORTED_EFFECTS:
        raise ValueError("unsupported effect type %r in %s" % (etype, source_label))

    target_name = str(effect.get("target", "self" if etype in SELF_TARGET_EFFECTS else "enemy"))
    target = me if target_name == "self" else enemy
    handler = sim.handlers.get(me.side)

    if etype == "damage":
        dtype = str(effect.get("damage_type", "physical"))
        amount = effect_amount(effect, me, enemy, rank)
        if handler is not None:
            amount = handler.modify_ability_damage(sim, me, enemy, ability_key, rank, effect, dtype, amount)
        sim.apply_damage(me, target, amount, dtype, source=source_label)

    elif etype == "heal":
        amount = effect_amount(effect, me, enemy, rank)
        sim.apply_heal(me, amount, source=source_label)

    elif etype == "shield":
        amount = effect_amount(effect, me, enemy, rank)
        duration = int(rank_value(effect.get("duration_ms", 3000), rank))
        sim.apply_shield(target, amount, duration, source_label)

    elif etype == "status":
        status_id = str(effect.get("status", ""))
        if not status_id:
            raise ValueError("status effect without status id in %s" % source_label)
        duration = int(rank_value(effect.get("duration_ms", 1000), rank))
        params = _ranked_mapping(dict(effect.get("params", {})), rank)
        max_stacks = int(effect.get("max_stacks", 1))
        stacking = str(effect.get("stacking", "refresh"))
        dot = _dot_payload(effect, me, enemy, rank, duration)
        sim.apply_status(
            target,
            status_id,
            duration,
            me.side,
            params=params,
            max_stacks=max_stacks,
            stacking=stacking,
            dot=dot,
            source=source_label,
        )

    elif etype == "empower_attack":
        duration = int(rank_value(effect.get("duration_ms", 4500), rank))
        payload = {
            "bonus": {
                "damage_type": str(effect.get("damage_type", "physical")),
                "amount": effect.get("amount"),
                "scaling": list(effect.get("scaling", ())),
            },
            "on_hit_status": list(effect.get("on_hit_status", ())),
            "on_hit_effects": list(effect.get("on_hit_effects", ())),
            "ability": ability_key,
            "bonus_multiplier": (
                handler.empower_attack_multiplier(me, ability_key, rank) if handler is not None else 1.0
            ),
        }
        sim.apply_status(
            me,
            "empower_attack",
            duration,
            me.side,
            params=payload,
            max_stacks=int(effect.get("charges", 1)),
            stacking="add_refresh" if int(effect.get("charges", 1)) > 1 else "refresh",
            source=source_label,
        )
        if bool(effect.get("reset_auto", True)):
            from .attacks import reset_auto_attack

            reset_auto_attack(sim, me)

    elif etype == "periodic_damage":
        dtype = str(effect.get("damage_type", "magic"))
        interval = max(1, int(effect.get("interval_ms", 500)))
        ticks = int(effect.get("ticks", 1))
        per_tick = effect_amount(effect, me, enemy, rank)
        for i in range(1, max(1, ticks) + 1):
            sim.queue.push(
                sim.now + interval * i,
                PHASE_DELAYED,
                "periodic_damage",
                actor=me.side,
                source_side=me.side,
                target_side=target.side,
                amount=per_tick,
                damage_type=dtype,
                source=source_label,
            )

    elif etype == "delayed":
        delay = max(1, int(rank_value(effect.get("delay_ms", 1000), rank)))
        sim.queue.push(
            sim.now + delay,
            PHASE_DELAYED,
            "delayed_effects",
            actor=me.side,
            source_side=me.side,
            target_side=enemy.side,
            effects=list(effect.get("effects", ())),
            ability_key=ability_key,
            rank=rank,
            source=source_label,
        )

    elif etype == "stat_buff":
        duration = int(rank_value(effect.get("duration_ms", 5000), rank))
        mods = []
        for mod in effect.get("mods", ()):
            resolved = dict(mod)
            for key in ("flat", "percent"):
                if key in resolved:
                    resolved[key] = _ranked(resolved[key], rank)
            mods.append(resolved)
        sim.apply_status(
            target,
            "stat_buff:%s" % ability_key,
            duration,
            me.side,
            params={"mods": mods},
            max_stacks=1,
            stacking="refresh",
            source=source_label,
        )
        # Permanent-for-the-duration health grants also heal by the same
        # amount immediately; expiry clamps health back down.
        for mod in mods:
            if str(mod.get("stat")) == "max_health" and float(mod.get("flat", 0.0)) > 0:
                target.hp += float(mod["flat"])

    elif etype == "resource":
        amount = effect_amount(effect, me, enemy, rank)
        restored = target.restore_resource(amount)
        sim.log("resource_gain", target.side, amount=round(restored, 3), source=source_label)

    elif etype == "cooldown_reset":
        key = str(effect.get("ability", ability_key))
        me.cooldowns[key] = 0
        sim.log("cooldown_reset", me.side, ability=key, source=source_label)
