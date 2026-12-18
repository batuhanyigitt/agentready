"""Offline selection against Store API-shaped catalogue rows."""
import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from run import Run, Blocked, candidates, cheapest


class SelectionTest(unittest.TestCase):
    def setUp(self):
        self.parents = [
            {"name": f"{kind} AR-{n:03}", "sku": f"AR-{n:03}", "variations": [
                {"id": n * 10 + i, "attributes": [{"name": "Size", "value": size}]}
                for i, size in enumerate("SML")]}
            for kind, n in [("Tee", 1), ("Hoodie", 2), ("Hoodie", 8)]]
        self.matches = candidates(self.parents, "Hoodie", "M")
        self.rows = [{"id": vid, "sku": sku, "is_in_stock": True,
                      "prices": {"price": price, "currency_code": "PLN", "currency_minor_unit": 2}}
                     for vid, sku, price in [(81, "AR-008-M", "1900"), (21, "AR-002-M", "1300")]]

    def test_selects_cheapest_matching_size(self):
        self.assertEqual(cheapest(self.matches, self.rows, "PLN"), ("AR-002-M", 21))

    def test_skips_unavailable_cheapest(self):
        self.rows[1]["is_in_stock"] = False
        self.assertEqual(cheapest(self.matches, self.rows, "PLN"), ("AR-008-M", 81))

    def test_no_stock(self):
        for row in self.rows:
            row["is_in_stock"] = False
        with self.assertRaisesRegex(Blocked, "unavailable"):
            cheapest(self.matches, self.rows, "PLN")

    def test_rejects_wrong_size(self):
        self.rows[0]["sku"] = "AR-008-S"
        with self.assertRaisesRegex(Blocked, "lookup_mismatch"):
            cheapest(self.matches, self.rows, "PLN")

    def test_duplicate_size(self):
        variants = self.parents[1]["variations"]
        variants[0]["attributes"] = variants[1]["attributes"]
        with self.assertRaisesRegex(Blocked, "ambiguous_variant"):
            candidates(self.parents, "Hoodie", "M")

    def test_missing_product(self):
        with self.assertRaisesRegex(Blocked, "no_match"):
            candidates(self.parents, "Vest", "M")

    def test_incomplete_response(self):
        with self.assertRaisesRegex(Blocked, "lookup_mismatch"):
            cheapest(self.matches, self.rows[:1], "PLN")

    def test_selected_id_reaches_cart_and_final_budget_still_applies(self):
        parents = {int(p["sku"][-3:]): p for p in self.parents}
        catalog = []
        for n in range(1, 61):
            parent = parents.get(n, dict(name="Other", sku=f"AR-{n:03}", variations=[{}, {}, {}]))
            catalog.append(dict(parent, prices={"currency_code": "PLN"}))
        cart = dict(items=[], payment_methods=["agentready_mock"], totals={"currency_code": "PLN"})
        version = "2026-04-08"
        handler = dict(id="mock_payment_handler", name="mock_payment_handler", version=version,
                       spec=f"https://ucp.dev/{version}/schemas/mock_payment_handler/spec",
                       config={"mode": "mock"})
        profile = {"ucp": dict(version=version, payment_handlers={"dev.mock.payment_handler": [handler]})}
        quote = dict(cart, items=[dict(sku="AR-002-M", quantity=1)],
                     shipping_rates=[dict(shipping_rates=[dict(selected=True)])],
                     totals=dict(currency_code="PLN", currency_minor_unit=2, total_price="3075"))
        for budget in (3075, 3074):
            args = SimpleNamespace(store="A", sku="auto", market="PL", product="Hoodie", size="M",
                                   budget=budget, model=None, purchase=False, steps=16, seconds=90, run_id="test")
            runner = Run(args, io.StringIO())
            replies = [catalog, cart, catalog, cart, profile, self.rows, [self.rows[1]], cart, {}, quote]
            with patch("run.subprocess.check_output", side_effect=[b"true", b"agentready_default\nagentready_default"]), \
                    patch.object(runner, "call", side_effect=replies) as api:
                if budget == 3075:
                    self.assertEqual(runner.execute(), "quoted")
                else:
                    with self.assertRaisesRegex(Blocked, "budget_exceeded"):
                        runner.execute()
                api.assert_any_call(8156, "wp-json/wc/store/v1/cart/add-item",
                                    {"id": 21, "quantity": 1}, action="add")
