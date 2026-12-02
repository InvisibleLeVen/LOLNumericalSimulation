"""Formula tests for stat growth and damage mitigation."""

import unittest

from topduel.domain.combatant import CombatantState
from topduel.domain.models import Build, ChampionDefinition, growth_factor
from topduel.engine.damage import damage_breakdown, mitigation_multiplier, resistance_multiplier
from tests.fixtures import champion


class GrowthTests(unittest.TestCase):
    def test_growth_factor_endpoints(self):
        self.assertEqual(growth_factor(1), 0.0)
        self.assertAlmostEqual(growth_factor(2), 0.72)
        self.assertAlmostEqual(growth_factor(18), 17.0)
        self.assertGreater(growth_factor(20), 19.0)

    def test_known_garen_health_and_ad(self):
        definition = ChampionDefinition.from_dict(
            {
                **champion(hp=690.0, ad=69.0),
                "stats": {
                    "health": {"base": 690, "growth": 98, "growth_formula": "lol_nonlinear_v1"},
                    "mana": {"base": 0, "growth": 0, "growth_formula": "lol_nonlinear_v1"},
                    "armor": {"base": 38, "growth": 4.2, "growth_formula": "lol_nonlinear_v1"},
                    "magic_resist": {"base": 32, "growth": 1.55, "growth_formula": "lol_nonlinear_v1"},
                    "attack_damage": {"base": 69, "growth": 4.5, "growth_formula": "lol_nonlinear_v1"},
                },
            }
        )
        self.assertAlmostEqual(definition.stat("health").at_level(1), 690.0)
        self.assertAlmostEqual(definition.stat("health").at_level(18), 2356.0)
        self.assertAlmostEqual(definition.stat("attack_damage").at_level(18), 145.5)

    def test_attack_speed_scales_from_base(self):
        data = champion(attack_speed=0.625)
        data["attack"]["attack_speed_growth_pct"] = 3.65
        state = CombatantState.create("A", ChampionDefinition.from_dict(data), 18, Build.from_dict({"Q": 1}))
        self.assertAlmostEqual(state.attack_speed(), 0.625 * (1.0 + 0.0365 * 17.0), places=6)


class DamageTests(unittest.TestCase):
    def test_resistance_multiplier(self):
        self.assertAlmostEqual(resistance_multiplier(0), 1.0)
        self.assertAlmostEqual(resistance_multiplier(100), 0.5)
        self.assertAlmostEqual(resistance_multiplier(-50), 2.0 - 100.0 / 150.0)

    def test_true_damage_ignores_resists(self):
        self.assertEqual(mitigation_multiplier("true", 500, 500), 1.0)

    def test_breakdown_reports_pre_and_post(self):
        data = damage_breakdown(100, "physical", 100, 0)
        self.assertAlmostEqual(data["post_mitigation"], 50.0)


if __name__ == "__main__":
    unittest.main()
