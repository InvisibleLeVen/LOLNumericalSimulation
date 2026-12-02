"""End-to-end tests against the checked-in pilot patch snapshot."""

import unittest
from pathlib import Path

from topduel.adapters.json_data import PatchRepository
from topduel.application.run_duel import CoverageError, run_duel
from topduel.application.run_matchups import run_matchups
from topduel.optimizer.search import search_matchup
from topduel.validation.data_validation import validate_patch


class PatchIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = PatchRepository("15.24.1")

    def test_snapshot_manifest_and_coverage(self):
        self.assertEqual(self.repo.patch, "15.24.1")
        self.assertEqual(len(self.repo.data_hash), 64)
        coverage = self.repo.coverage_summary()
        self.assertEqual(coverage.get("partial"), 13)
        self.assertEqual(coverage.get("approximate"), 63)
        roster = self.repo.roster_entries("all")
        self.assertEqual(sum(1 for entry in roster if entry.get("level1_complete")), 7)

    def test_data_validation_is_clean(self):
        report = validate_patch(self.repo)
        self.assertTrue(report.ok, [issue.message for issue in report.errors])

    def test_duel_has_full_reproducibility_fields(self):
        result = run_duel(self.repo, "Garen", "Darius", 6, budget="fast", use_cache=False)
        self.assertEqual(result["patch"], "15.24.1")
        self.assertEqual(result["level"], 6)
        self.assertEqual(result["data_hash"], self.repo.data_hash)
        self.assertIn(result["winner"], ("A", "B", "draw"))
        self.assertEqual(result["winner_champion"], "Darius")
        self.assertTrue(result["rules"]["all_abilities_hit"])
        self.assertIn("search", result)
        self.assertTrue(result["cache_key"])
        self.assertTrue(Path(result["log_path"]).exists())

    def test_stats_only_champion_requires_explicit_opt_in(self):
        class StatsOnly:
            champion_id = "SyntheticStatsOnly"
            coverage = "stats_only"
            has_mechanics = False

        from topduel.application.run_duel import _require_coverage

        with self.assertRaises(CoverageError):
            _require_coverage(StatsOnly(), allow_incomplete=False)
        _require_coverage(StatsOnly(), allow_incomplete=True)

        result = run_duel(
            self.repo,
            "Aatrox",
            "Garen",
            6,
            budget="fast",
            allow_incomplete=True,
            capture_log=False,
            use_cache=False,
        )
        self.assertFalse(result["complete"])
        self.assertEqual(result["champion_a"]["coverage"], "approximate")
        self.assertTrue(any("coverage is partial" in note or "coverage is approximate" in note for note in result["notes"]))

    def test_search_is_symmetric_when_sides_swap(self):
        forward = search_matchup(self.repo.get_champion("Garen"), self.repo.get_champion("Darius"), 6, budget="fast")
        reverse = search_matchup(self.repo.get_champion("Darius"), self.repo.get_champion("Garen"), 6, budget="fast")
        if forward.outcome.winner == "draw":
            self.assertEqual(reverse.outcome.winner, "draw")
        else:
            self.assertNotEqual(forward.outcome.winner, reverse.outcome.winner)
        self.assertAlmostEqual(forward.outcome.hp_a, reverse.outcome.hp_b, places=6)
        self.assertAlmostEqual(forward.outcome.hp_b, reverse.outcome.hp_a, places=6)

    def test_application_is_side_symmetric(self):
        forward = run_duel(
            self.repo, "Garen", "Darius", 6, budget="fast", capture_log=False, use_cache=False
        )
        reverse = run_duel(
            self.repo, "Darius", "Garen", 6, budget="fast", capture_log=False, use_cache=False
        )
        self.assertEqual(forward["winner_champion"], "Darius")
        self.assertEqual(reverse["winner_champion"], "Darius")
        self.assertAlmostEqual(
            forward["outcome"]["hp_fraction_a"], reverse["outcome"]["hp_fraction_b"], places=6
        )
        self.assertAlmostEqual(
            forward["outcome"]["hp_fraction_b"], reverse["outcome"]["hp_fraction_a"], places=6
        )
        self.assertIn("symmetry", forward["search"])
        self.assertEqual(forward["search"]["symmetry"]["forward_winner"], "Darius")
        self.assertEqual(forward["search"]["symmetry"]["reverse_winner"], "Darius")

    def test_matchup_batch_excludes_stats_only_by_default(self):
        batch = run_matchups(self.repo, [1, 6], pool="pilot", budget="fast")
        self.assertEqual(len(batch["champions"]), 7)
        self.assertEqual(len(batch["results"]), 21 * 2)
        self.assertEqual(set(batch["rankings_by_level"].keys()), {1, 6})
        self.assertEqual(len(batch["overall_ranking"]), 7)
        self.assertTrue(all(entry["coverage"] == "partial" for entry in batch["overall_ranking"]))


if __name__ == "__main__":
    unittest.main()
