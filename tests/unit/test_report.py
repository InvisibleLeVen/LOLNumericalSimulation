"""Static report generation tests."""

import json
import re
import unittest

from topduel.adapters.json_data import PatchRepository
from topduel.application.run_matchups import run_matchups
from topduel.web.report import render_report


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = PatchRepository("15.24.1")
        cls.batch = run_matchups(cls.repo, [6], pool="pilot", budget="fast")
        cls.html = render_report(cls.batch)

    def test_report_is_self_contained(self):
        self.assertIn("<!doctype html>", self.html)
        self.assertIn('id="report-data"', self.html)
        self.assertIn("id=\"line-chart\"", self.html)
        self.assertIn("id=\"heatmap\"", self.html)
        self.assertNotIn("<script src=", self.html)
        self.assertNotIn('src="http', self.html)
        self.assertNotIn('href="http', self.html)
        self.assertNotIn("@import", self.html)

    def test_embedded_payload_round_trips(self):
        match = re.search(
            r'<script id="report-data" type="application/json">(.*?)</script>',
            self.html,
            re.S,
        )
        self.assertIsNotNone(match)
        payload = json.loads(match.group(1).replace("<\\/", "</"))
        self.assertEqual(payload["patch"], "15.24.1")
        self.assertEqual(len(payload["champions"]), 7)
        self.assertEqual(len(payload["results"]), 21)
        self.assertEqual(payload["levels"], [6])
        self.assertTrue(payload["overall"])

    def test_report_mentions_scope_and_coverage(self):
        self.assertIn("not a ranked win rate", self.html)
        self.assertIn("partial", self.html)
        self.assertIn("standstill", self.html)


if __name__ == "__main__":
    unittest.main()
