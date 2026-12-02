"""Fixed-snapshot regression baseline for representative pilot matchups.

The expected values pin the current engine, search heuristic and 15.24.1 data.
An intentional rules/engine/data change should update this file together with a
review note; an accidental change should fail loudly.
"""

import unittest

from topduel.adapters.json_data import PatchRepository
from topduel.optimizer.search import search_matchup

GOLDEN = [
    {
        "level": 1,
        "a": "Garen",
        "b": "Darius",
        "winner": "A",
        "duration_ms": 11350,
        "hp_a": 52.383,
        "hp_b": 0.0,
        "build_a": {"Q": 0, "W": 0, "E": 1, "R": 0},
        "build_b": {"Q": 1, "W": 0, "E": 0, "R": 0},
        "policy_a": ["E"],
        "policy_b": ["Q"],
    },
    {
        "level": 6,
        "a": "Garen",
        "b": "Darius",
        "winner": "B",
        "duration_ms": 7617,
        "hp_a": 0.0,
        "hp_b": 295.606,
        "build_a": {"Q": 2, "W": 0, "E": 3, "R": 1},
        "build_b": {"Q": 3, "W": 2, "E": 0, "R": 1},
        "policy_a": ["E", "Q", "R"],
        "policy_b": ["Q", "W", "R"],
    },
    {
        "level": 6,
        "a": "Renekton",
        "b": "Teemo",
        "winner": "A",
        "duration_ms": 13606,
        "hp_a": 415.453,
        "hp_b": 0.0,
        "build_a": {"Q": 2, "W": 3, "E": 0, "R": 1},
        "build_b": {"Q": 3, "W": 0, "E": 2, "R": 1},
        "policy_a": ["W", "Q", "R"],
        "policy_b": ["Q", "R"],
    },
    {
        "level": 18,
        "a": "Darius",
        "b": "Jax",
        "winner": "A",
        "duration_ms": 8886,
        "hp_a": 562.828,
        "hp_b": 0.0,
        "build_a": {"Q": 5, "W": 5, "E": 5, "R": 3},
        "build_b": {"Q": 5, "W": 5, "E": 5, "R": 3},
        "policy_a": ["Q", "W", "R"],
        "policy_b": ["W", "Q", "E", "R"],
    },
    {
        "level": 20,
        "a": "Malphite",
        "b": "Teemo",
        "winner": "A",
        "duration_ms": 24600,
        "hp_a": 281.988,
        "hp_b": 0.0,
        "build_a": {"Q": 5, "W": 5, "E": 5, "R": 3},
        "build_b": {"Q": 5, "W": 5, "E": 5, "R": 3},
        "policy_a": ["E", "Q", "W", "R"],
        "policy_b": ["Q", "R"],
    },
]


class RegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = PatchRepository("15.24.1")

    def test_fixed_snapshot_matchups(self):
        for expected in GOLDEN:
            with self.subTest(level=expected["level"], a=expected["a"], b=expected["b"]):
                result = search_matchup(
                    self.repo.get_champion(expected["a"]),
                    self.repo.get_champion(expected["b"]),
                    expected["level"],
                    budget="fast",
                )
                self.assertEqual(result.outcome.winner, expected["winner"])
                self.assertEqual(result.outcome.duration_ms, expected["duration_ms"])
                self.assertAlmostEqual(result.outcome.hp_a, expected["hp_a"], places=3)
                self.assertAlmostEqual(result.outcome.hp_b, expected["hp_b"], places=3)
                self.assertEqual(result.build_a.as_dict(), expected["build_a"])
                self.assertEqual(result.build_b.as_dict(), expected["build_b"])
                self.assertEqual(list(result.policy_a.order), expected["policy_a"])
                self.assertEqual(list(result.policy_b.order), expected["policy_b"])


if __name__ == "__main__":
    unittest.main()
