"""Engine behaviour tests using small synthetic champions."""

import unittest

from topduel.domain.models import Build, ChampionDefinition, DuelRequest, SimulationRules
from topduel.engine.simulator import create_battle
from topduel.optimizer.policies import PriorityPolicy
from tests.fixtures import ability, champion, damage_ability


def make_request(level=1, **rule_overrides):
    rules = dict(
        level=level,
        max_duration_ms=3000,
        auto_attack=False,
        include_health_regen=False,
    )
    rules.update(rule_overrides)
    return DuelRequest(
        patch="test-patch",
        champion_a="A",
        champion_b="B",
        rules=SimulationRules(**rules),
    )


def defs(a_data, b_data):
    return ChampionDefinition.from_dict(a_data), ChampionDefinition.from_dict(b_data)


def run(a_data, b_data, build_a, build_b, policy_a, policy_b, request=None):
    definition_a, definition_b = defs(a_data, b_data)
    battle = create_battle(
        request or make_request(),
        definition_a,
        definition_b,
        Build.from_dict(build_a),
        Build.from_dict(build_b),
        log_level="full",
    )
    outcome = battle.run(
        {
            "A": PriorityPolicy(tuple(policy_a)),
            "B": PriorityPolicy(tuple(policy_b)),
        }
    )
    return battle, outcome


class AbilityTests(unittest.TestCase):
    def test_damage_and_cooldown(self):
        a = champion("A", abilities={"Q": damage_ability("Q", 100, "true", cast_time_ms=1, cooldown_ms=1000)})
        b = champion("B", hp=1000)
        battle, outcome = run(a, b, {"Q": 1}, {}, ("Q",), ())
        self.assertEqual(outcome.hp_b, 700.0)  # damage lands at 1, 1001, 2001ms
        casts = [event for event in battle.log_events if event["event"] == "cast_start"]
        self.assertEqual(len(casts), 4)  # starts at 0, 1000, 2000, 3000ms

    def test_mana_cost_limits_casts(self):
        a = champion(
            "A",
            mana=100,
            resource_type="mana",
            abilities={"Q": damage_ability("Q", 50, "true", cast_time_ms=1, cooldown_ms=1, cost=100)},
        )
        b = champion("B", hp=1000)
        battle, outcome = run(a, b, {"Q": 1}, {}, ("Q",), ())
        self.assertEqual(outcome.hp_b, 950.0)
        casts = [event for event in battle.log_events if event["event"] == "cast_start"]
        self.assertEqual(len(casts), 1)
        self.assertEqual(battle.combatants["A"].resource, 0.0)

    def test_shield_absorbs_before_health(self):
        b = champion(
            "B",
            hp=1000,
            abilities={
                "W": ability(
                    "W",
                    [{"type": "shield", "amount": 50, "duration_ms": 5000}],
                    cast_time_ms=1,
                    cooldown_ms=5000,
                )
            },
        )
        a = champion("A", abilities={"Q": damage_ability("Q", 100, "true", cast_time_ms=100)})
        battle, outcome = run(a, b, {"Q": 1}, {"W": 1}, ("Q",), ("W",))
        self.assertEqual(outcome.hp_b, 750.0)
        shield_logs = [event for event in battle.log_events if event["event"] == "shield"]
        self.assertTrue(shield_logs)
        damage_logs = [event for event in battle.log_events if event["event"] == "damage"]
        self.assertAlmostEqual(damage_logs[0]["shield_absorbed"], 50.0)

    def test_dodge_autos_causes_attack_misses(self):
        a = champion(
            "A",
            abilities={
                "W": ability(
                    "W",
                    [{"type": "status", "target": "self", "status": "dodge_autos", "duration_ms": 2000}],
                    cast_time_ms=1,
                )
            },
        )
        b = champion("B", hp=5000, ad=10)
        request = make_request(auto_attack=True)
        battle, _ = run(a, b, {"W": 1}, {}, ("W",), (), request)
        misses = [event for event in battle.log_events if event["event"] == "attack_miss"]
        self.assertTrue(any(event["reason"] == "dodge" for event in misses))

    def test_stun_blocks_casting_after_batch(self):
        a = champion(
            "A",
            abilities={
                "Q": ability(
                    "Q",
                    [{"type": "status", "target": "enemy", "status": "stun", "duration_ms": 2000}],
                    cast_time_ms=1,
                )
            },
        )
        b = champion("B", abilities={"Q": damage_ability("Q", 10, "true", cast_time_ms=1, cooldown_ms=100)})
        request = make_request(max_duration_ms=2500)
        battle, _ = run(a, b, {"Q": 1}, {"Q": 1}, ("Q",), ("Q",), request)
        b_casts = [
            event
            for event in battle.log_events
            if event.get("actor") == "B" and event["event"] == "cast_start"
        ]
        # One cast at t=0 before the stun resolves; nothing during the stun;
        # then casts resume after 2000ms.
        self.assertEqual(b_casts[0]["time_ms"], 0)
        self.assertTrue(all(event["time_ms"] >= 2000 for event in b_casts[1:]))


class PrecombatTests(unittest.TestCase):
    def _battle(self, melee_kwargs, ranged_kwargs):
        melee = champion("Melee", ad=0.0, **melee_kwargs)
        ranged = champion("Ranged", ad=0.0, attack_range=500, **ranged_kwargs)
        request = DuelRequest(
            patch="test-patch",
            champion_a="Melee",
            champion_b="Ranged",
            rules=SimulationRules(
                level=1,
                max_duration_ms=100,
                auto_attack=True,
                include_health_regen=False,
                precombat_autos=3,
                precombat_gapcloser_autos=1,
            ),
        )
        definition_a, definition_b = defs(melee, ranged)
        return create_battle(
            request,
            definition_a,
            definition_b,
            Build.from_dict({"Q": 1}),
            Build.from_dict({"Q": 1}),
            log_level="full",
        )

    def test_melee_without_gap_closer_takes_three_autos_and_ability(self):
        battle = self._battle(
            {"abilities": {"Q": damage_ability("Q", 50, "true")}},
            {"abilities": {"Q": damage_ability("Q", 100, "true")}, "combat_range_type": "ranged"},
        )
        self.assertEqual(battle.combatants["A"].hp, 900.0)
        self.assertEqual(battle.combatants["B"].hp, 1000.0)
        precombat = [e for e in battle.log_events if e["event"] == "precombat_auto"]
        self.assertEqual(len(precombat), 3)
        self.assertEqual(battle.combatants["B"].cooldowns["Q"], 1000)

    def test_gap_closer_reduces_autos_and_resolves_ability(self):
        battle = self._battle(
            {
                "abilities": {"Q": damage_ability("Q", 50, "true")},
                "gap_closer_abilities": ["Q"],
            },
            {"abilities": {"Q": damage_ability("Q", 100, "true")}, "combat_range_type": "ranged"},
        )
        self.assertEqual(battle.combatants["A"].hp, 900.0)
        self.assertEqual(battle.combatants["B"].hp, 950.0)
        precombat = [e for e in battle.log_events if e["event"] == "precombat_auto"]
        self.assertEqual(len(precombat), 1)
        self.assertEqual(battle.combatants["A"].cooldowns["Q"], 1000)

    def test_two_melee_champions_have_no_precombat(self):
        battle = self._battle(
            {"abilities": {"Q": damage_ability("Q", 50, "true")}},
            {"abilities": {"Q": damage_ability("Q", 100, "true")}, "combat_range_type": "melee"},
        )
        self.assertEqual(battle.combatants["A"].hp, 1000.0)
        self.assertEqual(battle.combatants["B"].hp, 1000.0)


class DoTTests(unittest.TestCase):
    def test_on_hit_poison_ticks_are_logged(self):
        passive = {
            "name": "Poison",
            "description": "",
            "effects": [
                {
                    "trigger": "on_hit",
                    "type": "status",
                    "target": "enemy",
                    "status": "poison",
                    "duration_ms": 5000,
                    "max_stacks": 1,
                    "stacking": "refresh",
                    "dot": {
                        "damage_type": "magic",
                        "amount": 20,
                        "tick_interval_ms": 1000,
                        "ticks": 5,
                    },
                }
            ],
        }
        a = champion("A", ad=10, passive=passive)
        b = champion("B", hp=10000, ad=0)
        request = make_request(auto_attack=True, max_duration_ms=3000)
        battle, _ = run(a, b, {}, {}, (), (), request)
        poison_ticks = [
            event
            for event in battle.log_events
            if event["event"] == "damage" and event.get("source") == "poison"
        ]
        self.assertGreaterEqual(len(poison_ticks), 2)


class DeterminismTests(unittest.TestCase):
    def test_identical_battles_produce_identical_results(self):
        a = champion("A", abilities={"Q": damage_ability("Q", 100, "true", cast_time_ms=50, cooldown_ms=1000)})
        b = champion("B", hp=1000, ad=0)
        request = make_request(auto_attack=True, max_duration_ms=5000)
        battle1, outcome1 = run(a, b, {"Q": 1}, {}, ("Q",), (), request)
        battle2, outcome2 = run(a, b, {"Q": 1}, {}, ("Q",), (), request)
        self.assertEqual(outcome1.summary(), outcome2.summary())
        self.assertEqual(len(battle1.log_events), len(battle2.log_events))
        self.assertEqual(
            [event["time_ms"] for event in battle1.log_events],
            [event["time_ms"] for event in battle2.log_events],
        )


if __name__ == "__main__":
    unittest.main()
