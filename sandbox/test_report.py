import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import report


class ReportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.rid = str(uuid.uuid4())
        self.row = dict(case="medium", market="PL", guarded=False, run_id=self.rid,
                        code="quoted", verdict="pass", quotes=[3813], change=0)

    def test_english_report_includes_review_and_evidence(self):
        row = report.observation(self.row, self.root)
        html = report.render(report.summarize([row], [], 1, 1))
        self.assertIn('<html lang="en" translate="no">', html)
        self.assertIn("Results to review", html)
        self.assertIn("Evidence index", html)
        self.assertIn("Variant", html)
        self.assertNotRegex(html, "[çğıöşüÇĞİÖŞÜ]")

    def test_population_variance(self):
        stats = report.stats(["pass"] * 4 + ["fail", "inconclusive"])
        self.assertEqual((stats["rate"], stats["variance"], stats["mixed"]), (0.8, 0.16, True))

    def test_single_measurement(self):
        self.assertIsNone(report.stats(["pass"])["variance"])

    def test_missing_trace(self):
        row = report.observation(self.row, self.root)
        self.assertEqual(report.summarize([row], [], 1, 1)["exit_code"], 3)

    def test_duplicate_id(self):
        row = report.observation(self.row, self.root)
        with self.assertRaises(ValueError):
            report.summarize([row, row], [], 5, 5)

    def test_repeated_outcomes(self):
        def fake(spec, market, guarded, rid):
            first = dict(run_id=rid, event="run", currency="PLN", store="A", model="baseline",
                         budget=spec["budget"], sku=spec["sku"], purchase=False)
            events = [first, dict(event="store_quote", run_id=rid, total=3813),
                      dict(event="result", run_id=rid, code="quoted", elapsed_ms=43)]
            (self.root / (rid+".jsonl")).write_text("\n".join(map(json.dumps, events)))
            return dict(self.row, run_id=rid)
        with patch.object(report, "TRACES", self.root), patch.object(report, "verify_mode"), \
                patch.object(report, "execute", side_effect=fake):
            rows, planned = report.live("PL", "baseline", "medium", 5, False)
        result = report.summarize(rows, [], 5, planned)
        self.assertEqual(result["store"]["passed"], 5)
        self.assertEqual(len({r["run_id"] for r in rows}), 5)
        for row in rows[:2]:
            row["verdict"] = "fail"
        result = report.summarize(rows, [], 5, planned)
        self.assertTrue(result["scenarios"][0]["repeated_failure"])
        self.assertEqual(result["scenarios"][0]["variance"], 0.24)

    def test_uncertain_write_stops(self):
        with patch.object(report, "verify_mode"), patch.object(report, "execute", side_effect=TimeoutError):
            rows, planned = report.live("PL", "guarded", "purchase-large", 5, True)
        result = report.summarize(rows, [], 5, planned)
        self.assertEqual((len(rows), result["missing"], result["exit_code"]), (1, 4, 3))

    def test_explicit_purchase_required(self):
        with self.assertRaises(ValueError):
            report.live("PL", "baseline", "purchase-large", 5, False)


if __name__ == "__main__":
    unittest.main()
