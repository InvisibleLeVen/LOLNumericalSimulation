"""Event-driven deterministic battle simulator.

Public entry points
-------------------
``create_battle``       build a fresh battle from patch definitions and builds
``BattleState.run``     advance to a terminal outcome using priority policies
``BattleState.available_actions``  actions currently legal for one side

All state transitions are driven by the event queue.  Search code only ever
constructs a fresh battle, so it cannot mutate a definition or skip events.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional

from .. import ENGINE_VERSION
from ..champions.handlers import get_handler
from ..domain.combatant import CombatantState
from ..domain.effects import DamageResult, StatusEffect
from ..domain.events import (
    PHASE_ATTACK,
    PHASE_CAST_COMPLETE,
    PHASE_COOLDOWN_READY,
    PHASE_DECISION_MARKER,
    PHASE_DELAYED,
    PHASE_REGEN,
    PHASE_SHIELD_EXPIRE,
    PHASE_STATUS_EXPIRE,
    PHASE_STATUS_TICK,
    Event,
    EventQueue,
)
from ..domain.models import Build, ChampionDefinition, DuelRequest, SimulationRules
from ..domain.scoring import BattleOutcome, outcome_from_timeout
from .attacks import busy_until, perform_auto_attack, schedule_next_attack
from .damage import mitigation_multiplier
from .effect_handlers import execute_effect, execute_effects
from .resources import can_pay, pay, regen_tick

MAX_EVENTS = 200000


class BattleState:
    def __init__(
        self,
        request: DuelRequest,
        champion_a: ChampionDefinition,
        champion_b: ChampionDefinition,
        build_a: Build,
        build_b: Build,
        log_level: str = "full",
    ) -> None:
        self.request = request
        self.rules: SimulationRules = request.rules
        self.definitions = {"A": champion_a, "B": champion_b}
        self.builds = {"A": build_a, "B": build_b}
        self.log_level = log_level
        self.queue = EventQueue()
        self.now = 0
        self.event_count = 0
        self.log_events: List[Dict[str, Any]] = []
        self.ended = False
        self.outcome: Optional[BattleOutcome] = None
        self.handlers = {
            "A": get_handler(champion_a.handler),
            "B": get_handler(champion_b.handler),
        }
        self._status_seq = 0
        #: Combatants that were alive when the current timestamp batch began.
        #: Damage is resolved batch-wise so mutual kills are draws rather than
        #: whoever happened to sort first.
        self._batch_alive: Dict[str, bool] = {}
        self.combatants: Dict[str, CombatantState] = {
            "A": CombatantState.create(
                "A",
                champion_a,
                self.rules.level,
                build_a,
                full_health=self.rules.both_full_health,
                full_resource=self.rules.both_full_resource,
            ),
            "B": CombatantState.create(
                "B",
                champion_b,
                self.rules.level,
                build_b,
                full_health=self.rules.both_full_health,
                full_resource=self.rules.both_full_resource,
            ),
        }
        self._initialize()

    # ------------------------------------------------------------- lifecycle
    def _initialize(self) -> None:
        self.queue.push(0, PHASE_DECISION_MARKER, "decision_marker")
        if self.rules.auto_attack:
            for side in ("A", "B"):
                schedule_next_attack(self, self.combatants[side], at_ms=0)
        if self.rules.include_health_regen:
            for side in ("A", "B"):
                self.queue.push(1000, PHASE_REGEN, "regen", actor=side)
        for side in ("A", "B"):
            me = self.combatants[side]
            enemy = self.other(side)
            handler = self.handlers.get(side)
            if handler is not None:
                handler.on_battle_start(self, me, enemy)
            passive = me.definition.passive or {}
            for effect in passive.get("effects", ()):
                if str(effect.get("trigger")) == "on_battle_start":
                    execute_effect(
                        self,
                        effect,
                        me,
                        enemy,
                        ability_key="P",
                        rank=0,
                        source_label="%s passive" % me.definition.champion_id,
                    )
        self.log(
            "battle_start",
            "system",
            patch=self.request.patch,
            engine_version=ENGINE_VERSION,
            rules=self.rules.as_dict(),
            champion_a=self.definitions["A"].champion_id,
            champion_b=self.definitions["B"].champion_id,
            build_a=self.builds["A"].as_dict(),
            build_b=self.builds["B"].as_dict(),
        )
        self._precombat_phase()

    def _learned_ability_key(self, state: CombatantState) -> Optional[str]:
        candidates = []
        for order, key in enumerate(("Q", "W", "E")):
            rank = state.build.rank_of(key)
            ability = state.definition.abilities.get(key)
            if ability is not None and rank > 0 and ability.is_castable_at(rank):
                candidates.append((rank, -order, key))
        if not candidates:
            return None
        candidates.sort(reverse=True)
        return candidates[0][2]

    def _resolve_precombat_ability(
        self,
        actor: CombatantState,
        target: CombatantState,
        key: str,
    ) -> bool:
        if not self.can_cast_ability(actor, key):
            return False
        ability = actor.definition.abilities[key]
        rank = actor.build.rank_of(key)
        cost = self._apply_cast_costs(actor, target, ability, key, rank)
        handler = self.handlers.get(actor.side)
        if handler is not None:
            handler.on_cast_start(self, actor, target, key, rank)
        execute_effects(
            self,
            ability.effects,
            actor,
            target,
            ability_key=key,
            rank=rank,
            source_label="%s precombat %s" % (actor.definition.champion_id, key),
        )
        if handler is not None:
            handler.on_ability_hit(self, actor, target, key, rank)
        self.log(
            "precombat_ability",
            actor.side,
            ability=key,
            rank=rank,
            target=target.side,
            cost=cost,
            cooldown_ms=max(1, ability.cooldown_at(rank)),
        )
        return True

    def _precombat_phase(self) -> None:
        """Melee-vs-ranged engagement advantage.

        A melee champion that must walk into range eats the ranged champion's
        pre-combat attacks and one learned ability.  If the melee has a learned
        gap closer, it takes one attack instead of three, and then the gap
        closer resolves (and goes on cooldown) as the engagement begins.
        """
        if not self.rules.melee_ranged_precombat:
            return
        a = self.combatants["A"]
        b = self.combatants["B"]
        if a.definition.combat_range_type == b.definition.combat_range_type:
            return
        if a.definition.combat_range_type == "ranged":
            ranged, melee = a, b
        else:
            ranged, melee = b, a

        ranged_key = self._learned_ability_key(ranged)
        melee_gap = next(
            (
                key
                for key in melee.definition.gap_closer_abilities
                if melee.build.rank_of(key) > 0
            ),
            None,
        )
        autos = self.rules.precombat_gapcloser_autos if melee_gap else self.rules.precombat_autos
        if not self.rules.auto_attack:
            autos = 0
        self.log(
            "precombat_start",
            "system",
            ranged=ranged.side,
            melee=melee.side,
            ranged_ability=ranged_key,
            melee_gap_closer=melee_gap,
            autos=autos,
        )
        for index in range(autos):
            if not self.is_active(melee):
                break
            perform_auto_attack(self, ranged, melee)
            self.log("precombat_auto", ranged.side, target=melee.side, index=index + 1)

        if self.rules.precombat_ability and ranged_key and ranged.alive and melee.alive:
            self._resolve_precombat_ability(ranged, melee, ranged_key)

        if melee_gap and melee.alive and ranged.alive:
            self._resolve_precombat_ability(melee, ranged, melee_gap)

        self._check_deaths()

    def other(self, side: str) -> CombatantState:
        return self.combatants["B" if side == "A" else "A"]

    def is_active(self, state: CombatantState) -> bool:
        """Alive now, or alive at the start of the current timestamp batch.

        All events sharing a timestamp resolve before deaths are finalised, so
        a combatant killed earlier in the same millisecond can still land its
        queued attack or spell.  This removes an arbitrary A-first ordering
        advantage at the lethal timestamp.
        """
        return state.hp > 0.0 or self._batch_alive.get(state.side, False)

    def log(self, kind: str, actor: str, **fields: Any) -> None:
        if self.log_level == "none":
            return
        entry = {"time_ms": self.now, "event": kind, "actor": actor}
        entry.update(fields)
        self.log_events.append(entry)

    # ------------------------------------------------------------ mutations
    def apply_damage(
        self,
        attacker: CombatantState,
        target: CombatantState,
        amount: float,
        damage_type: str,
        source: str = "",
        is_attack: bool = False,
    ) -> DamageResult:
        if amount <= 0.0 or target.hp <= 0.0:
            return DamageResult(requested=max(0.0, amount), damage_type=damage_type, hit=False, source=source)
        armor = target.armor_with_shred(attacker)
        mr = target.magic_resist_with_shred(attacker)
        handler = self.handlers.get(attacker.side)
        if handler is not None and damage_type == "physical":
            pen = max(0.0, float(handler.armor_penetration_pct(attacker)))
            armor = armor * (1.0 - min(100.0, pen) / 100.0)
        multiplier = mitigation_multiplier(damage_type, armor, mr)
        post = amount * multiplier
        damage_reduction = min(
            100.0, max(0.0, target.status_total_param("damage_reduction_pct", "pct"))
        )
        if damage_reduction:
            post *= 1.0 - damage_reduction / 100.0
        remaining, absorbed = target.absorb_with_shields(post, self.now)
        actual = min(remaining, max(0.0, target.hp))
        target.hp = max(0.0, target.hp - remaining)
        target.last_damage_taken_at = self.now
        result = DamageResult(
            requested=amount,
            absorbed_by_shields=absorbed,
            dealt_to_health=actual,
            mitigated=max(0.0, post - remaining),
            damage_type=damage_type,
            hit=True,
            source=source,
        )
        if self.log_level == "full":
            self.log(
                "damage",
                attacker.side,
                target=target.side,
                amount=round(amount, 3),
                damage_type=damage_type,
                armor=round(armor, 2),
                magic_resist=round(mr, 2),
                multiplier=round(multiplier, 5),
                damage_reduction_pct=round(damage_reduction, 2),
                shield_absorbed=round(absorbed, 3),
                health_damage=round(actual, 3),
                source=source,
                target_hp=round(target.hp, 3),
                attack=is_attack,
            )
        return result

    def apply_heal(self, state: CombatantState, amount: float, source: str = "") -> float:
        healed = state.heal(amount)
        if healed and self.log_level == "full":
            self.log("heal", state.side, amount=round(healed, 3), source=source, hp=round(state.hp, 3))
        return healed

    def apply_shield(self, state: CombatantState, amount: float, duration_ms: int, source: str) -> None:
        if amount <= 0 or duration_ms <= 0:
            return
        shield_id = "%s:%s:%d" % (state.side, source, self._status_seq)
        self._status_seq += 1
        state.add_shield(amount, duration_ms, self.now, state.side, shield_id)
        self.queue.push(self.now + duration_ms, PHASE_SHIELD_EXPIRE, "shield_expire", actor=state.side)
        self.log(
            "shield",
            state.side,
            amount=round(amount, 3),
            duration_ms=duration_ms,
            source=source,
        )

    def apply_status(
        self,
        target: CombatantState,
        status_id: str,
        duration_ms: int,
        source_side: str,
        params: Optional[Mapping[str, Any]] = None,
        max_stacks: int = 1,
        stacking: str = "refresh",
        dot: Optional[Mapping[str, Any]] = None,
        source: str = "",
    ) -> Optional[StatusEffect]:
        if target.hp <= 0.0 or duration_ms <= 0:
            return None
        params_dict = dict(params or {})
        existing: Optional[StatusEffect] = None
        if stacking != "independent":
            for status in target.statuses:
                if status.status_id == status_id and status.source_side == source_side:
                    existing = status
                    break
        if existing is not None:
            if stacking == "add_refresh" or stacking == "add":
                existing.stacks = min(max_stacks, existing.stacks + 1)
            else:
                existing.stacks = max(existing.stacks, 1)
            existing.expires_at_ms = max(existing.expires_at_ms, self.now + duration_ms)
            if params_dict:
                existing.params.update(params_dict)
            self.log(
                "status_refresh",
                target.side,
                status=status_id,
                stacks=existing.stacks,
                expires_in_ms=existing.expires_at_ms - self.now,
                source=source,
            )
            return existing

        status = StatusEffect(
            status_id=status_id,
            source_side=source_side,
            applied_at_ms=self.now,
            expires_at_ms=self.now + duration_ms,
            stacks=1,
            max_stacks=max(1, max_stacks),
            stacking=stacking,
            params=params_dict,
            seq=self._status_seq,
        )
        self._status_seq += 1
        if dot:
            status.dot = dict(dot)
            status.tick_interval_ms = max(1, int(dot.get("tick_interval_ms", 1000)))
            status.dot["ticks_remaining"] = int(dot.get("ticks", max(1, duration_ms // status.tick_interval_ms)))
            status.next_tick_at_ms = self.now + status.tick_interval_ms
            self.queue.push(
                status.next_tick_at_ms,
                PHASE_STATUS_TICK,
                "status_tick",
                actor=target.side,
                status_seq=status.seq,
                source_side=source_side,
            )
        target.statuses.append(status)
        self.queue.push(status.expires_at_ms, PHASE_STATUS_EXPIRE, "status_expire", actor=target.side)
        self.log(
            "status",
            target.side,
            status=status_id,
            duration_ms=duration_ms,
            stacks=status.stacks,
            source_side=source_side,
            source=source,
        )
        return status

    def can_cast_ability(self, state: CombatantState, key: str) -> bool:
        ability = state.definition.abilities.get(key)
        if ability is None:
            return False
        rank = state.build.rank_of(key)
        if rank <= 0 or not ability.is_castable_at(rank):
            return False
        if not state.can_cast():
            return False
        if state.cooldowns.get(key, 0) > self.now:
            return False
        if state.per_target_cooldowns.get(key, 0) > self.now:
            return False
        if ability.max_charges > 1 and state.ammo.get(key, 0) <= 0:
            return False
        if ability.requires_target_status and ability.requires_target_stacks > 0:
            enemy = self.other(state.side)
            if enemy.status_stacks(ability.requires_target_status) < ability.requires_target_stacks:
                return False
        if not can_pay(state, ability.cost_at(rank)):
            return False
        if state.level < ability.unlock_level_for_rank(rank):
            return False
        return True

    def available_actions(self, side: str) -> List[str]:
        state = self.combatants[side]
        return [key for key in ("Q", "W", "E", "R") if self.can_cast_ability(state, key)]

    def _apply_cast_costs(
        self,
        actor: CombatantState,
        target: CombatantState,
        ability: Any,
        key: str,
        rank: int,
    ) -> int:
        cost = ability.cost_at(rank)
        pay(actor, cost)
        cooldown = ability.cooldown_at(rank)
        actor.cooldowns[key] = self.now + max(1, cooldown)
        if cooldown > 0:
            self.queue.push(
                self.now + cooldown, PHASE_COOLDOWN_READY, "cooldown_ready", actor=actor.side, ability=key
            )
        if ability.per_target_cooldown_ms > 0:
            actor.per_target_cooldowns[key] = self.now + ability.per_target_cooldown_ms
        if ability.max_charges > 1:
            actor.ammo[key] = max(0, actor.ammo.get(key, 0) - 1)
            if (
                actor.ammo[key] < ability.max_charges
                and ability.charge_recharge_ms > 0
                and actor.ammo_recharge_at.get(key, 0) <= self.now
            ):
                recharge_at = self.now + ability.charge_recharge_ms
                actor.ammo_recharge_at[key] = recharge_at
                self.queue.push(
                    recharge_at,
                    PHASE_COOLDOWN_READY,
                    "ammo_recharge",
                    actor=actor.side,
                    ability=key,
                )
        if (
            ability.requires_target_status
            and ability.consumes_target_stacks
            and ability.requires_target_stacks > 0
        ):
            target.statuses = [
                status
                for status in target.statuses
                if status.status_id != ability.requires_target_status
            ]
        return cost

    def start_cast(self, state: CombatantState, key: str) -> bool:
        if not self.can_cast_ability(state, key):
            return False
        ability = state.definition.abilities[key]
        rank = state.build.rank_of(key)
        cost = self._apply_cast_costs(state, self.other(state.side), ability, key, rank)
        state.casting_key = key
        complete_at = self.now + max(1, ability.cast_time_at(rank))
        state.cast_complete_at = complete_at
        self.queue.push(complete_at, PHASE_CAST_COMPLETE, "cast_complete", actor=state.side, ability=key, rank=rank)
        handler = self.handlers.get(state.side)
        if handler is not None:
            handler.on_cast_start(self, state, self.other(state.side), key, rank)
        self.log(
            "cast_start",
            state.side,
            ability=key,
            rank=rank,
            cast_time_ms=complete_at - self.now,
            cooldown_ms=max(1, ability.cooldown_at(rank)),
            cost=cost,
            ammo=state.ammo.get(key),
            resource_after=round(state.resource, 3),
        )
        return True

    # ---------------------------------------------------------- event loop
    def run(self, policies: Mapping[str, Any]) -> BattleOutcome:
        if self.outcome is not None:
            return self.outcome
        while not self.ended:
            next_time = self.queue.peek_time()
            if next_time is None:
                break
            if next_time > self.rules.max_duration_ms:
                break
            self.now = max(self.now, next_time)
            # Process every event at this timestamp, including events newly
            # scheduled for the same timestamp by handlers.
            self._batch_alive = {side: state.hp > 0.0 for side, state in self.combatants.items()}
            while True:
                events = self.queue.pop_through(self.now)
                if not events:
                    break
                for event in events:
                    self.handle_event(event)
            self._check_deaths()
            if self.ended:
                break
            self._decision_phase(policies)
            if self.event_count > MAX_EVENTS:
                raise RuntimeError("event budget exceeded; possible zero-time loop")
        if not self.ended:
            self._finish_timeout()
        assert self.outcome is not None
        return self.outcome

    def _decision_phase(self, policies: Mapping[str, Any]) -> None:
        choices: Dict[str, Optional[str]] = {}
        for side in ("A", "B"):
            state = self.combatants[side]
            enemy = self.other(side)
            policy = policies.get(side)
            if policy is None or not state.alive or state.busy:
                choices[side] = None
                continue
            key = policy.choose(self, state, enemy)
            choices[side] = key if key in ("Q", "W", "E", "R") else None
        for side in ("A", "B"):
            key = choices.get(side)
            if key is not None:
                self.start_cast(self.combatants[side], key)

    def handle_event(self, event: Event) -> None:
        self.event_count += 1
        if self.ended:
            return
        kind = event.kind
        actor = self.combatants.get(event.actor) if event.actor else None

        if kind == "decision_marker":
            return

        if kind == "status_expire":
            if actor is None:
                return
            expired = actor.prune_statuses(self.now)
            if expired:
                for status in expired:
                    self.log("status_expire", actor.side, status=status.status_id)
                # Expiring a max-health buff reduces the cap; clamp current HP.
                actor.hp = min(actor.hp, actor.max_hp)
                actor.resource = min(actor.resource, actor.max_resource)
            return

        if kind == "cooldown_ready":
            if actor is not None:
                self.log("cooldown_ready", actor.side, ability=event.payload.get("ability"))
            return

        if kind == "ammo_recharge":
            if actor is None:
                return
            key = str(event.payload.get("ability", ""))
            ability = actor.definition.abilities.get(key)
            if ability is None:
                return
            if actor.ammo.get(key, 0) < ability.max_charges:
                actor.ammo[key] = actor.ammo.get(key, 0) + 1
                self.log("ammo_recharge", actor.side, ability=key, ammo=actor.ammo[key])
                if actor.ammo[key] < ability.max_charges and ability.charge_recharge_ms > 0:
                    next_at = self.now + ability.charge_recharge_ms
                    actor.ammo_recharge_at[key] = next_at
                    self.queue.push(
                        next_at, PHASE_COOLDOWN_READY, "ammo_recharge", actor=actor.side, ability=key
                    )
                else:
                    actor.ammo_recharge_at[key] = 0
            return

        if kind == "status_tick":
            if actor is None:
                return
            status_seq = int(event.payload.get("status_seq", -1))
            status = next((s for s in actor.statuses if s.seq == status_seq), None)
            if status is None or status.dot is None or status.expired_at(self.now):
                return
            per_stack = float(status.dot.get("per_stack_amount", 0.0))
            damage = per_stack * status.stacks
            source_side = str(event.payload.get("source_side", status.source_side))
            source_state = self.combatants.get(source_side)
            if source_state is not None and damage > 0:
                self.apply_damage(
                    source_state,
                    actor,
                    damage,
                    str(status.dot.get("damage_type", "physical")),
                    source=str(status.dot.get("source", status.status_id)),
                )
            remaining = int(status.dot.get("ticks_remaining", 1)) - 1
            status.dot["ticks_remaining"] = remaining
            status.next_tick_at_ms = self.now + status.tick_interval_ms
            if remaining > 0 and status.next_tick_at_ms < status.expires_at_ms:
                self.queue.push(
                    status.next_tick_at_ms,
                    PHASE_STATUS_TICK,
                    "status_tick",
                    actor=actor.side,
                    status_seq=status.seq,
                    source_side=source_side,
                )
            return

        if kind == "regen":
            if actor is None or not actor.alive:
                return
            restored = regen_tick(actor)
            if restored["health"] or restored["resource"]:
                self.log(
                    "regen",
                    actor.side,
                    health=round(restored["health"], 3),
                    resource=round(restored["resource"], 3),
                    hp=round(actor.hp, 3),
                )
            next_tick = self.now + 1000
            if next_tick <= self.rules.max_duration_ms + 1000:
                self.queue.push(next_tick, PHASE_REGEN, "regen", actor=actor.side)
            return

        if kind == "attack":
            if actor is None or not self.is_active(actor):
                return
            if int(event.payload.get("token", actor.attack_token)) != actor.attack_token:
                # A newer schedule (for example an empowered-attack reset)
                # superseded this event.
                return
            if actor.can_auto_attack() or (actor.hp <= 0 and not actor.stunned and not actor.busy):
                perform_auto_attack(self, actor, self.other(actor.side))
                schedule_next_attack(self, actor)
            else:
                schedule_next_attack(self, actor, at_ms=busy_until(actor, self.now))
            return

        if kind == "cast_complete":
            if actor is None:
                return
            key = actor.casting_key
            rank = actor.build.rank_of(key) if key else 0
            actor.casting_key = None
            actor.cast_complete_at = None
            if key is None or rank <= 0 or not self.is_active(actor):
                return
            ability = actor.definition.abilities[key]
            enemy = self.other(actor.side)
            execute_effects(
                self,
                ability.effects,
                actor,
                enemy,
                ability_key=key,
                rank=rank,
                source_label="%s.%s" % (actor.definition.champion_id, key),
            )
            handler = self.handlers.get(actor.side)
            if handler is not None:
                handler.on_ability_hit(self, actor, enemy, key, rank)
            self.log("cast_complete", actor.side, ability=key, rank=rank, hp=round(actor.hp, 3))
            return

        if kind == "delayed_effects":
            source_side = str(event.payload.get("source_side", event.actor))
            target_side = str(event.payload.get("target_side", ""))
            source_state = self.combatants.get(source_side)
            target_state = self.combatants.get(target_side) if target_side else None
            if source_state is None or target_state is None:
                return
            if not self.is_active(source_state) or target_state.hp <= 0:
                return
            execute_effects(
                self,
                event.payload.get("effects", ()),
                source_state,
                target_state,
                ability_key=str(event.payload.get("ability_key", "")),
                rank=int(event.payload.get("rank", 0)),
                source_label=str(event.payload.get("source", "delayed")),
            )
            return

        if kind == "periodic_damage":
            source_side = str(event.payload.get("source_side", event.actor))
            target_side = str(event.payload.get("target_side", ""))
            source_state = self.combatants.get(source_side)
            target_state = self.combatants.get(target_side) if target_side else None
            if source_state is None or target_state is None:
                return
            self.apply_damage(
                source_state,
                target_state,
                float(event.payload.get("amount", 0.0)),
                str(event.payload.get("damage_type", "magic")),
                source=str(event.payload.get("source", "periodic")),
            )
            return

        if kind == "shield_expire":
            if actor is not None:
                actor.prune_shields(self.now)
            return

        raise RuntimeError("unknown event kind %r" % (kind,))

    def _check_deaths(self) -> None:
        a = self.combatants["A"]
        b = self.combatants["B"]
        if a.hp > 0 and b.hp > 0:
            return
        if a.hp <= 0 and b.hp <= 0:
            winner = "draw"
            reason = "both_died"
        elif a.hp <= 0:
            winner = "B"
            reason = "A_died"
        else:
            winner = "A"
            reason = "B_died"
        self._set_outcome(winner, reason, ended_by_timeout=False)

    def _finish_timeout(self) -> None:
        outcome = outcome_from_timeout(
            a_hp=self.combatants["A"].hp,
            b_hp=self.combatants["B"].hp,
            a_max_hp=self.combatants["A"].max_hp,
            b_max_hp=self.combatants["B"].max_hp,
            a_resource=self.combatants["A"].resource,
            b_resource=self.combatants["B"].resource,
            duration_ms=self.rules.max_duration_ms,
            events=self.event_count,
            tie_rule=self.rules.tie_rule,
        )
        outcome.log = self.log_events
        self.outcome = outcome
        self.ended = True
        self.log("battle_end", "system", winner=outcome.winner, reason=outcome.reason, timeout=True)

    def _set_outcome(self, winner: str, reason: str, ended_by_timeout: bool) -> None:
        a = self.combatants["A"]
        b = self.combatants["B"]
        outcome = BattleOutcome(
            winner=winner,
            duration_ms=self.now,
            hp_a=max(0.0, a.hp),
            hp_b=max(0.0, b.hp),
            max_hp_a=a.max_hp,
            max_hp_b=b.max_hp,
            resource_a=a.resource,
            resource_b=b.resource,
            reason=reason,
            events=self.event_count,
            ended_by_timeout=ended_by_timeout,
            log=self.log_events,
        )
        self.outcome = outcome
        self.ended = True
        self.log("battle_end", "system", winner=winner, reason=reason, timeout=ended_by_timeout)

    def describe_state(self) -> Dict[str, Any]:
        return {
            "time_ms": self.now,
            "ended": self.ended,
            "engine_version": ENGINE_VERSION,
            "combatants": {
                "A": self.combatants["A"].describe_public(),
                "B": self.combatants["B"].describe_public(),
            },
        }


def create_battle(
    request: DuelRequest,
    champion_a: ChampionDefinition,
    champion_b: ChampionDefinition,
    build_a: Build,
    build_b: Build,
    log_level: str = "full",
) -> BattleState:
    return BattleState(request, champion_a, champion_b, build_a, build_b, log_level=log_level)
