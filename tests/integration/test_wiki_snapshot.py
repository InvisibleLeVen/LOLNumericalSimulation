"""Wiki-first 26.23 snapshot checks."""

import unittest
from pathlib import Path

from topduel.adapters.json_data import PatchRepository
from topduel.validation.data_validation import validate_patch


class WikiSnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = PatchRepository("26.23")

    def test_manifest_is_revision_pinned(self):
        manifest = self.repo.manifest
        self.assertEqual(manifest["patch"], "26.23")
        self.assertEqual(len(manifest["data_hash"]), 64)
        module_source = manifest["sources"][0]
        self.assertEqual(module_source["kind"], "wiki_champion_stats")
        self.assertTrue(module_source.get("revid"))
        self.assertTrue(module_source.get("timestamp"))
        self.assertGreater(manifest["counts"]["roster_champions"], 0)

    def test_gnar_q_matches_wiki_revision(self):
        gnar = self.repo.get_champion("Gnar")
        self.assertEqual(gnar.attack_range, 175)
        self.assertEqual(gnar.combat_range_type, "ranged")
        q = gnar.abilities["Q"]
        self.assertEqual(q.cooldown_ms[0], 16000)
        self.assertEqual(q.effects[0]["damage_type"], "physical")
        self.assertEqual(q.effects[0]["amount"][:2], [5.0, 45.0])
        self.assertEqual(q.effects[0]["scaling"][0]["stat"], "attack_damage")
        self.assertAlmostEqual(q.effects[0]["scaling"][0]["ratio"], 1.35)
        # Rank 1 = 5 + 135% of 60 AD.
        self.assertAlmostEqual(
            q.effects[0]["amount"][0] + q.effects[0]["scaling"][0]["ratio"] * 60,
            86.0,
        )

    def test_wiki_snapshot_validates(self):
        report = validate_patch(self.repo)
        self.assertTrue(report.ok, [issue.message for issue in report.errors])


if __name__ == "__main__":
    unittest.main()
