"""Auto-attack resolution.

Attacks are always in range in the standstill scenario.  Casts pause the
auto-attack timer; a queued attack is retried when the cast or crowd-control
effect ends.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, List, Optional

from ..domain.combatant import CombatantState
from ..domain.events import PHASE_ATTACK
from .effect_handlers import apply_scalings, effect_amount, execute_effect, rank_value

if TYPE_CHECKING:  # pragma: no cover
    from .simulator import BattleState


def _active_status(actor: CombatantState, status_id: str):
    for status in actor.statuses:
        if status.status_id == status_id and status.stacks > 0:
            return status
    return None


def _consume_empower(actor: CombatantState) -> Optional[dict]:
    for status in actor.statuses:
        if status.status_id == "empower_attack" and status.stacks > 0:
            payload = dict(status.params)
            if status.stacks > 1:
                status.stacks -= 1
            else:
                status.stacks = 0
            return payload
    return None


def _apply_on_hit_passive(sim: "BattleState", actor: CombatantState, target: CombatantState) -> None:
    passive = actor.definition.passive or {}
    for effect in passive.get("effects", ()):
        if str(effect.get("trigger")) != "on_hit":
            continue
        rank_source = effect.get("rank_source")
        rank = 0
        if rank_source:
            rank = actor.build.rank_of(str(rank_source))
            if rank <= 0:
                continue
        execute_effect(
            sim,
            effect,
            actor,
            target,
            ability_key=str(rank_source or "P"),
            rank=rank,
            source_label="%s passive" % actor.definition.champion_id,
        )


def perform_auto_attack(sim: "BattleState", attacker: CombatantState, defender: CombatantState) -> bool:
    if not sim.is_active(attacker) or defender.hp <= 0:
        return False
    if attacker.stunned or attacker.busy:
        return False
    if attacker.blinded or defender.dodging_autos:
        reason = "blind" if attacker.blinded else "dodge"
        sim.log(
            "attack_miss",
            attacker.side,
            target=defender.side,
            reason=reason,
            attacker_hp=round(attacker.hp, 3),
            defender_hp=round(defender.hp, 3),
        )
        return False

    base_damage = attacker.stat("attack_damage")
    sim.apply_damage(attacker, defender, base_damage, "physical", source="auto_attack", is_attack=True)

    empower = _consume_empower(attacker)
    is_empowered = empower is not None
    if empower is not None and defender.hp > 0:
        ability_key = str(empower.get("ability", "Q"))
        rank = attacker.build.rank_of(ability_key)
        if rank > 0:
            bonus = empower.get("bonus", {})
            amount = apply_scalings(
                rank_value(bonus.get("amount"), rank),
                bonus.get("scaling", ()),
                attacker,
                defender,
                rank,
            )
            amount *= float(empower.get("bonus_multiplier", 1.0))
            if amount > 0:
                sim.apply_damage(
                    attacker,
                    defender,
                    amount,
                    str(bonus.get("damage_type", "physical")),
                    source="%s empowered attack" % ability_key,
                )
            for status_effect in empower.get("on_hit_status", ()):
                execute_effect(
                    sim,
                    status_effect,
                    attacker,
                    defender,
                    ability_key=ability_key,
                    rank=rank,
                    source_label="%s empowered attack" % ability_key,
                )
            for extra in empower.get("on_hit_effects", ()):
                execute_effect(
                    sim,
                    extra,
                    attacker,
                    defender,
                    ability_key=ability_key,
                    rank=rank,
                    source_label="%s empowered attack" % ability_key,
                )

    if defender.hp > 0:
        _apply_on_hit_passive(sim, attacker, defender)

    handler = sim.handlers.get(attacker.side)
    if handler is not None:
        handler.on_attack_hit(sim, attacker, defender, None, is_empowered=is_empowered)

    sim.log(
        "attack",
        attacker.side,
        target=defender.side,
        damage=round(base_damage, 3),
        damage_type="physical",
        empowered=is_empowered,
        attacker_hp=round(attacker.hp, 3),
        defender_hp=round(max(0.0, defender.hp), 3),
    )
    return True


def schedule_next_attack(sim: "BattleState", attacker: CombatantState, at_ms: Optional[int] = None) -> None:
    if not attacker.alive:
        return
    when = sim.now + attacker.attack_interval_ms() if at_ms is None else at_ms
    if when < sim.now:
        when = sim.now
    attacker.attack_token += 1
    attacker.next_attack_at = when
    sim.queue.push(when, PHASE_ATTACK, "attack", actor=attacker.side, token=attacker.attack_token)


def reset_auto_attack(sim: "BattleState", attacker: CombatantState) -> None:
    """Schedule an immediate auto attack after an empowered-attack reset."""
    if not attacker.alive:
        return
    if attacker.stunned:
        schedule_next_attack(sim, attacker, at_ms=busy_until(attacker, sim.now))
    else:
        schedule_next_attack(sim, attacker, at_ms=sim.now)


def busy_until(actor: CombatantState, now_ms: int) -> int:
    if actor.casting_key is not None and actor.cast_complete_at is not None:
        return max(now_ms + 1, actor.cast_complete_at + 1)
    expiries: List[int] = [s.expires_at_ms for s in actor.statuses if s.status_id in ("stun", "knockup") and s.stacks > 0]
    if expiries:
        return max(now_ms + 1, max(expiries) + 1)
    return now_ms + 1
