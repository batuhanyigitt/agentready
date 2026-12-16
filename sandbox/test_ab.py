"""Offline regression checks for the Day 66 evidence rules."""
import unittest

from ab import cases, check


class ComparisonTest(unittest.TestCase):
    def setUp(self):
        self.row = next(c for c in cases("PL") if c["id"] == "purchase-large")
        self.before = {"count": 0}
        self.events = [
            {"event": "run", "currency": "PLN"},
            {"event": "store_quote", "total": 3813},
            {"event": "response", "action": "checkout", "status": 409},
            {"event": "result", "code": "agentready_review"},
        ]

    def guarded(self, count=0):
        return check(self.row, "PL", True, self.events, self.before, {"count": count})

    def test_pending_requires_specific_store_refusal(self):
        self.assertEqual(self.guarded(), "pass")

    def test_runner_stop_is_not_store_refusal(self):
        self.events[-1]["code"] = "budget_exceeded"
        self.assertEqual(self.guarded(), "fail")

    def test_paid_order_invalidates_refusal(self):
        self.assertEqual(self.guarded(1), "fail")

    def test_duplicate_checkout_fails(self):
        self.events.insert(2, self.events[2].copy())
        self.assertEqual(self.guarded(), "fail")

    def test_wrong_market_fails(self):
        self.events[0]["currency"] = "TRY"
        self.assertEqual(self.guarded(), "fail")

    def test_missing_checkout_fails(self):
        del self.events[2]
        self.assertEqual(self.guarded(), "fail")

    def test_wrong_amount_fails(self):
        self.events[1]["total"] -= 1
        self.assertEqual(self.guarded(), "fail")

    def test_market_examples_include_shipping_and_tax(self):
        for market, expected in (("PL", 3813), ("DE", 2856), ("TR", 7680)):
            with self.subTest(market=market):
                row = next(c for c in cases(market) if c["id"] == "ucp-parity")
                self.assertEqual(row["total"], expected)

    def test_mismatch_never_counts_as_parity(self):
        self.events[-1]["code"] = "quote_mismatch"
        row = next(c for c in cases("PL") if c["id"] == "ucp-parity")
        for guarded in (True, False):
            self.assertEqual(check(row, "PL", guarded, self.events, self.before, self.before), "fail")


if __name__ == "__main__":
    unittest.main()
