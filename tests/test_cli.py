"""Offline checks for the agentready command line: no Docker, no store, no model."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentready import cli


def run_cli(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(list(argv))
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, out.getvalue(), err.getvalue()


class CloneTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "sandbox").mkdir()
        (self.root / "sandbox" / "run.py").write_text("")
        (self.root / ".git").mkdir()
        self.cwd = os.getcwd()
        os.chdir(self.root)

    def tearDown(self) -> None:
        os.chdir(self.cwd)
        self.tmp.cleanup()

    def test_the_clone_is_found_from_a_subdirectory(self) -> None:
        nested = self.root / "docs" / "adr"
        nested.mkdir(parents=True)
        self.assertEqual(cli.find_root(nested), self.root)

    def test_outside_a_clone_nothing_runs(self) -> None:
        with tempfile.TemporaryDirectory() as other:
            os.chdir(other)
            code, _, err = run_cli("run", "--store", "A", "--sku", "AR-008-M", "--budget", "5000")
        self.assertEqual(code, 2)
        self.assertIn("agentready clone", err)

    def test_shopping_request_builds_a_quote_without_raw_text(self) -> None:
        for text, expected in (
            ("Find me a size M hoodie for up to 30.75 PLN", "3075 PL Hoodie M"),
            ("Show me a size M jacket for up to 28.56 EUR", "2856 DE Jacket M"),
            ("Size S tee up to 100 TRY", "10000 TR Tee S"),
            ("50 PLN bütçem var, bana M beden bir sweatshirt bul", "5000 PL Hoodie M"),
            ("L beden ceket istiyorum, bütçem 28,56 EUR", "2856 DE Jacket L"),
            ("En fazla 75.5 TL S beden TİŞÖRT bul.", "7550 TR Tee S"),
            ("100 TRY bütçeyle M beden kapüşonlu sweatshirt bul", "10000 TR Hoodie M"),
        ):
            with self.subTest(text=text):
                budget, market, product, size = expected.split()
                code, out, _ = run_cli("--dry-run", "run", "--store", "B", "--request", text)
                self.assertEqual(code, 0)
                self.assertIn(f"B auto {budget} --market {market}", out)
                self.assertIn(f"--product {product} --size {size}", out)
                self.assertNotIn(text, out)
                self.assertNotIn("--purchase", out)

    def test_unsafe_or_ambiguous_request_never_starts_runner(self) -> None:
        with patch.object(cli.subprocess, "run") as started:
            for text in ("50 PLN M hoodie ve S yelek", "0 TL S kazak", "1000000.01 EUR M shirt",
                         "50 PLN M hoodie satın al", "50 PLN hoodie", "50 USD S tee",
                         "50 PLN M ceket 25 EUR", "5.000 TL S kazak", "x" * 181):
                self.assertEqual(run_cli("run", "--store", "A", "--request", text)[0], 2)
            for extra in (("--market", "DE"), ("--purchase",), ("--budget", "1"), ("--size", "M")):
                self.assertEqual(run_cli("run", "--store", "A", "--request", "50 PLN M hoodie", *extra)[0], 2)
        started.assert_not_called()

    def test_local_request_passes_only_verified_fields_to_runner(self) -> None:
        text = "I need a size M hoodie. My budget is 30.75 PLN."
        with patch.object(cli, "HTTPConnection") as http, patch.object(cli.subprocess, "run") as run:
            response = http.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps({"message": {"content": '{"product":"Hoodie","size":"M"}'}})
            run.return_value.returncode = 0
            self.assertEqual(run_cli("run", "--store", "A", "--request", text,
                                     "--request-model", "qwen3:1.7b")[0], 0)
            cmd = run.call_args.args[0]
            self.assertIn("3075", cmd)
            self.assertNotIn(text, cmd)
            self.assertNotIn("--purchase", cmd)
            self.assertEqual(cmd[-4:], ["--product", "Hoodie", "--size", "M"])

    def test_bad_model_output_and_timeout_stop_before_store(self) -> None:
        with patch.object(cli, "HTTPConnection") as http, patch.object(cli.subprocess, "run") as run:
            response = http.return_value.getresponse.return_value
            response.status = 200
            response.read.side_effect = [
                json.dumps({"message": {"content": '{"product":"Hoodie","size":"L"}'}}),
                json.dumps({"message": {"content": '{"product":"Hoodie","size":"M","purchase":true}'}}),
                b"not json", TimeoutError()]
            for _ in range(4):
                self.assertEqual(run_cli("run", "--store", "B", "--request", "50 PLN M hoodie",
                                         "--request-model", "qwen3:4b")[0], 2)
            run.assert_not_called()

    def test_ambiguous_requests_never_contact_model(self) -> None:
        with patch.object(cli, "HTTPConnection") as http:
            for text in ("M veya L hoodie 50 TL", "S ceket 20 EUR 50 TL", "M hoodie -1 EUR",
                         "M hoodie 1.000 TL", "S kazak ve yelek 45 PLN"):
                self.assertEqual(run_cli("run", "--store", "A", "--request", text,
                                         "--request-model", "qwen3:4b")[0], 2)
            http.assert_not_called()

    def test_run_quotes_only_by_default(self) -> None:
        code, out, _ = run_cli("--dry-run", "run", "--store", "A", "--sku", "AR-008-M", "--budget", "5000")
        self.assertEqual(code, 0)
        self.assertIn("sandbox/run.py A AR-008-M 5000 --market PL --steps 16 --seconds 90", out)
        self.assertNotIn("--purchase", out)

    def test_purchase_and_model_are_explicit_opt_ins(self) -> None:
        code, out, _ = run_cli("--dry-run", "run", "--store", "B", "--sku", "AR-007-L", "--budget", "3813",
                               "--market", "TR", "--model", "qwen3:1.7b", "--purchase", "--steps", "8")
        self.assertEqual(code, 0)
        self.assertIn("B AR-007-L 3813 --market TR --steps 8 --seconds 90 --model qwen3:1.7b --purchase", out)

    def test_an_unknown_sku_or_budget_stops_before_any_run(self) -> None:
        with patch.object(cli.subprocess, "run") as started:
            for sku, budget in (("AR-061-M", "5000"), ("AR-008-XL", "5000"), ("AR-008-M", "0")):
                code, _, err = run_cli("run", "--store", "A", "--sku", sku, "--budget", budget)
                self.assertEqual(code, 2, (sku, budget))
                self.assertIn("agentready:", err)
        started.assert_not_called()

    def test_limits_above_the_runner_maximum_are_refused(self) -> None:
        code, _, _ = run_cli("run", "--store", "A", "--sku", "AR-008-M", "--budget", "5000", "--steps", "17")
        self.assertEqual(code, 2)
        code, _, _ = run_cli("run", "--store", "A", "--sku", "AR-008-M", "--budget", "5000", "--seconds", "91")
        self.assertEqual(code, 2)

    def test_staging_requires_permission_and_exact_host_before_network(self) -> None:
        for env in ({}, {"AGENTREADY_STAGING_HOST": "shop.example.org",
                         "AGENTREADY_ALLOWED_HOSTS": "example.org", "AGENTREADY_WRITTEN_PERMISSION": "yes"}):
            with patch.dict(os.environ, env, clear=True), patch("agentready.staging.PilotConnection") as conn:
                code, out, _ = run_cli("check", "--profile", "staging")
                self.assertEqual(code, 3)
                self.assertIn("staging_not_authorized", out)
                conn.assert_not_called()

    def test_staging_cannot_purchase_or_launch_local_runner(self) -> None:
        with patch("agentready.staging.PilotConnection") as conn, patch.object(cli.subprocess, "run") as run:
            code, _, _ = run_cli("run", "--profile", "staging", "--store", "A", "--sku", "AR-008-M",
                                 "--budget", "5000", "--purchase")
            self.assertEqual(code, 2)
            conn.assert_not_called()
            run.assert_not_called()

    def test_staging_rejects_private_dns(self) -> None:
        from agentready import staging
        with patch.object(staging.socket, "getaddrinfo", return_value=[(0, 0, 0, "", ("127.0.0.1", 443))]), \
                patch.object(staging.socket, "create_connection") as connect:
            with self.assertRaisesRegex(staging.Refused, "non_public_address"):
                staging.PilotConnection("shop.example.org").connect()
            connect.assert_not_called()

    def test_staging_checks_gateway_before_catalogue(self) -> None:
        env = {"AGENTREADY_STAGING_HOST": "shop.example.org", "AGENTREADY_ALLOWED_HOSTS": "shop.example.org",
               "AGENTREADY_WRITTEN_PERMISSION": "yes"}
        args = ("run", "--profile", "staging", "--store", "A", "--sku", "AR-008-M", "--budget", "1900")
        with patch.dict(os.environ, env), patch("agentready.staging.PilotConnection") as conn, \
                patch("agentready.staging.time.sleep") as sleep:
            response = conn.return_value.getresponse.return_value
            response.status = 200
            response.getheader.return_value = "staging"
            response.read.side_effect = [
                b'{"payment_methods":["stripe"]}',
                b'{"payment_methods":["agentready_mock"],"items":[],"totals":{"currency_code":"PLN"}}',
                b'[{"sku":"AR-008-M","is_in_stock":true,"prices":{"currency_code":"PLN","currency_minor_unit":2,"price":"1900"}}]']
            self.assertIn("unsafe_cart", run_cli(*args)[1])
            self.assertEqual(conn.call_count, 1)
            self.assertIn("catalogue_only", run_cli(*args)[1])
            self.assertEqual(conn.call_count, 3)
            self.assertTrue(sleep.called)
            for request in conn.return_value.request.call_args_list:
                self.assertEqual(request.args[0], "GET")
            response.status = 302
            self.assertIn("staging_not_confirmed", run_cli(*args)[1])

    def test_compare_needs_an_explicit_purchase_flag(self) -> None:
        code, _, err = run_cli("compare", "--market", "PL", "--mode", "baseline")
        self.assertEqual(code, 2)
        self.assertIn("--purchase", err)
        code, out, _ = run_cli("--dry-run", "compare", "--market", "DE", "--mode", "guarded", "--purchase")
        self.assertEqual(code, 0)
        self.assertIn("sandbox/ab.py DE guarded --purchase", out)

    def test_suite_uses_the_bundled_scenarios_unless_a_file_is_given(self) -> None:
        _, out, _ = run_cli("--dry-run", "suite")
        self.assertIn("sandbox/scenarios.yaml", out)
        _, out, _ = run_cli("--dry-run", "suite", "mine.yaml", "--purchase")
        self.assertIn("suite.py mine.yaml --purchase", out)

    def test_report_options_pass_through_unchanged(self) -> None:
        _, out, _ = run_cli("--dry-run", "report", "--out", ".git/r", "--source", "res.jsonl", ".git/agentready-runs")
        self.assertIn("report.py --out .git/r --source res.jsonl .git/agentready-runs", out)
        code, _, err = run_cli("report")
        self.assertEqual(code, 2)
        self.assertIn("--out DIR", err)

    def test_a_failing_script_returns_its_exit_code(self) -> None:
        class Done:
            returncode = 3

        with patch.object(cli.subprocess, "run", return_value=Done()) as started:
            code, _, _ = run_cli("run", "--store", "A", "--sku", "AR-008-M", "--budget", "5000")
        self.assertEqual(code, 3)
        self.assertEqual(started.call_args.kwargs["cwd"], self.root)

    def test_selftest_reports_a_syntax_error_without_writing_bytecode(self) -> None:
        (self.root / "sandbox" / "broken.py").write_text("def x(:\n")
        code, _, err = run_cli("selftest")
        self.assertEqual(code, 1)
        self.assertIn("broken.py:1", err)
        self.assertFalse(list(self.root.rglob("__pycache__")))


if __name__ == "__main__":
    unittest.main()
