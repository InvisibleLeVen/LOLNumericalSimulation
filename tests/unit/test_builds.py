"""Legal build enumeration and upgrade-path tests."""

import unittest

from topduel.adapters.json_data import PatchRepository
from topduel.optimizer.builds import legal_builds


class BuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = PatchRepository("15.24.1")
        cls.garen = cls.repo.get_champion("Garen")

    def _check_build(self, build, level):
        total = sum(build.rank_of(key) for key in ("Q", "W", "E", "R"))
        self.assertEqual(total, min(level, 18))
        self.assertEqual(len(build.upgrade_path), min(level, 18))
        for key in ("Q", "W", "E"):
            rank = build.rank_of(key)
            self.assertLessEqual(rank, 5)
            if rank:
                self.assertGreaterEqual(level, 2 * rank - 1)
        r = build.rank_of("R")
        self.assertLessEqual(r, 3)
        if r:
            self.assertGreaterEqual(level, (6, 11, 16)[r - 1])
        current = {"Q": 0, "W": 0, "E": 0, "R": 0}
        for champion_level, key in build.upgrade_path:
            current[key] += 1
            rank = current[key]
            if key == "R":
                self.assertGreaterEqual(champion_level, (6, 11, 16)[rank - 1])
            else:
                self.assertGreaterEqual(champion_level, 2 * rank - 1)
        for key in ("Q", "W", "E", "R"):
            self.assertEqual(current[key], build.rank_of(key))

    def test_level_one_has_three_single_point_builds(self):
        builds = legal_builds(self.garen, 1)
        self.assertEqual(len(builds), 3)
        self.assertEqual({build.as_dict()[key] for build in builds for key in ("Q", "W", "E")}, {0, 1})

    def test_level_eighteen_only_all_max(self):
        builds = legal_builds(self.garen, 18)
        self.assertEqual(len(builds), 1)
        self.assertEqual(builds[0].as_dict(), {"Q": 5, "W": 5, "E": 5, "R": 3})
        self.assertEqual(builds[0].unspent_points, 0)

    def test_levels_nineteen_twenty_report_unspent_points(self):
        for level in (19, 20):
            builds = legal_builds(self.garen, level)
            self.assertEqual(len(builds), 1)
            self.assertEqual(builds[0].unspent_points, level - 18)
            self._check_build(builds[0], level)

    def test_all_builds_at_every_level_are_legal(self):
        for level in range(1, 21):
            builds = legal_builds(self.garen, level)
            self.assertTrue(builds)
            for build in builds:
                self._check_build(build, level)

    def test_no_duplicate_rank_vectors(self):
        for level in range(1, 21):
            keys = [build.key() for build in legal_builds(self.garen, level)]
            self.assertEqual(len(keys), len(set(keys)))


if __name__ == "__main__":
    unittest.main()
