"""Offline storefront checks."""
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

from agentready import public

PRODUCT = {"id": 1, "name": "Tee", "is_in_stock": False,
           "prices": {"price": "0", "currency_code": "PLN"}}


class PublicChecks(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_and_free_product(self):
        read = AsyncMock(side_effect=[
            ("ok", b'{"namespaces":["wc/store/v1"]}'),
            ("ok", b'{"ucp":{"version":"2026-04-08"}}'),
            ("ok", json.dumps([PRODUCT]).encode()),
        ])
        result = await public.scan("shop.example", read)
        self.assertEqual(result, {"store_api": "ok", "ucp": "ok", "product": "ok"})
        self.assertEqual([call.args[0] for call in read.await_args_list], [
            "https://shop.example/wp-json/", "https://shop.example/.well-known/ucp",
            "https://shop.example/wp-json/wc/store/v1/products?per_page=1",
        ])

    async def test_partial_failure(self):
        read = AsyncMock(side_effect=[("timeout", b""), ("http_404", b""), ("ok", b"[]")])
        self.assertEqual(await public.scan("shop.example", read),
                         {"store_api": "timeout", "ucp": "http_404", "product": "empty_catalog"})

    def test_bad_responses(self):
        for name, raw in [("store_api", b'{"namespaces":"wc/store/v1"}'),
                          ("ucp", b'{"ucp":null}'), ("product", b'[{"id":true}]')]:
            with self.subTest(name=name):
                self.assertEqual(public.evaluate(name, raw), "invalid_data")
        self.assertEqual(public.evaluate("ucp", b"<html>"), "invalid_json")

    @patch.dict(os.environ, {}, clear=True)
    @patch("builtins.print")
    def test_requires_permission(self, output):
        self.assertEqual(public.check(False), 2)
        self.assertEqual(json.loads(output.call_args.args[0])["code"], "not_authorized")

    def test_partial_report_explains_timeout_and_empty_catalog(self):
        report = public.render("shop.example", {"store_api": "ok", "ucp": "timeout",
                                                "product": "empty_catalog"})
        self.assertIn("1 of 3 checks passed", report)
        self.assertIn("shop.example", report)
        self.assertIn("inconclusive", report)
        self.assertIn("No public products", report)

    def test_report_escapes_values(self):
        report = public.render("<script>", dict.fromkeys(public.PATHS, "<script>"))
        self.assertNotIn("<script>", report)
        self.assertIn("&lt;script&gt;", report)
