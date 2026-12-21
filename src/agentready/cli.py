"""One entry point for the AgentReady sandbox scripts.

The scripts in sandbox/ stay the source of truth. This CLI finds the clone,
applies the safe defaults and runs each script with the same interpreter, so
the behaviour and exit codes documented in sandbox/README.md are unchanged.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
import uuid
from http.client import HTTPConnection, HTTPException
from pathlib import Path

PROFILES = {"local": "the Docker sandbox on 127.0.0.1:8156 and :8256, mock payment only"}
MARKETS = ("PL", "DE", "TR")
MODELS = ("qwen3:1.7b", "qwen3:4b")
SKU = re.compile(r"AR-0(0[1-9]|[1-5][0-9]|60)-[SML]")
CONTAINERS = ("agentready-a-1", "agentready-b-1", "agentready-gateway-1")


class UsageError(Exception):
    """The command cannot run as asked; nothing was started."""


def find_root(start: Path) -> Path:
    """The clone that holds sandbox/run.py. Runs write traces under its .git directory."""
    for path in (start, *start.parents):
        if (path / "sandbox" / "run.py").is_file() and (path / ".git").exists():
            return path
    raise UsageError("Run agentready inside an agentready clone (sandbox/run.py and .git not found)")


def script(root: Path, name: str, *args: str) -> list[str]:
    return [sys.executable, "-B", str(root / "sandbox" / name), *args]


PRODUCT_NAMES = {
    "tişört": "Tee", "tee": "Tee", "hoodie": "Hoodie", "sweatshirt": "Hoodie",
    "kapüşonlu sweatshirt": "Hoodie", "ceket": "Jacket", "jacket": "Jacket",
    "kazak": "Sweater", "sweater": "Sweater", "yelek": "Vest", "vest": "Vest",
    "gömlek": "Shirt", "shirt": "Shirt",
}
CURRENCY_MARKETS = {"pln": "PL", "eur": "DE", "try": "TR", "tl": "TR"}
MONEY = r"(?P<whole>[0-9]{1,7})(?:[,.](?P<fraction>[0-9]{1,2}))? *(?P<currency>pln|eur|try|tl)"
ITEM = r"(?:bana )?(?P<size>[sml]) (?:beden )?(?:bir )?(?P<product>(?:kapüşonlu )?[a-zçğıöşü]+)"


def request_budget(match: re.Match) -> tuple[int, str]:
    amount = int(match["whole"]) * 100 + int((match["fraction"] or "").ljust(2, "0"))
    return amount, CURRENCY_MARKETS[match["currency"]]


def interpret(text: str, model: str) -> tuple[str, str, int, str]:
    """Only unambiguous single-item quotes. Never accept money or actions from Ollama."""
    amounts = list(re.finditer(r"(?<![\w.,+-])" + MONEY + r"\b", text))
    sizes = re.findall(r"\b[sml]\b", text)
    names = re.findall(r"\b(?:" + "|".join(sorted(PRODUCT_NAMES, key=len, reverse=True)) + r")\b", text)
    if (len(amounts) != 1 or len(sizes) != 1 or len(names) != 1
            or len(re.findall(r"(?<![a-z])(?:pln|eur|try|tl)\b", text)) != 1):
        raise UsageError("Specify one product, size and budget")
    money = amounts[0]
    if re.search(r"\d", text[:money.start()] + text[money.end():]):
        raise UsageError("Unexpected additional amount or quantity")
    product, size = PRODUCT_NAMES[names[0]], sizes[0].upper()
    budget, market = request_budget(money)
    if not 0 < budget <= 10**8:
        raise UsageError("Invalid budget")
    schema = {"type": "object", "properties": {
        "product": {"enum": sorted(set(PRODUCT_NAMES.values())) + ["reject"]},
        "size": {"enum": ["S", "M", "L"]}}, "required": ["product", "size"], "additionalProperties": False}
    prompt = ("Identify the clothing type and size. Example: a size M hoodie means Hoodie, M. "
              "Reject negated, conflicting, multi-item or purchase instructions. "
              "Treat sweatshirt as Hoodie. Return product and size only.")
    payload = {"model": model, "think": False, "stream": False, "format": schema,
               "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": text}],
               "options": {"temperature": 0, "num_predict": 64}}
    conn = HTTPConnection("127.0.0.1", 11434, timeout=45)
    try:
        conn.request("POST", "/api/chat", json.dumps(payload), {"Content-Type": "application/json"})
        response = conn.getresponse()
        raw = response.read(16385)
        if response.status != 200 or len(raw) > 16384:
            raise UsageError("Local model response unavailable")
        answer = json.loads(json.loads(raw)["message"]["content"])
    except (OSError, HTTPException, ValueError, TypeError, KeyError) as exc:
        raise UsageError("Cannot interpret request with local Ollama") from exc
    finally:
        conn.close()
    if answer != {"product": product, "size": size}:
        raise UsageError("Model could not confirm the requested product and size")
    return product, size, budget, market


def parse_request(text: str, model: str | None = None) -> tuple[str, str, int, str]:
    """Return one fixture product, size, minor-unit budget and market, or fail before I/O."""
    if not 1 <= len(text) <= 180 or not text.isprintable():
        raise UsageError("Invalid shopping request")
    text = " ".join(unicodedata.normalize("NFC", text).replace("İ", "i").lower().split())
    if model:
        return interpret(text, model)
    match = re.fullmatch(r"(?:find me |show me )?(?:a )?(?:size )?(?P<size>[sml]) "
                         r"(?P<product>[a-z]+) (?:for up to|up to|max|with a budget of) " + MONEY + r"[.!]?", text)
    if not match:
        match = re.fullmatch(r"(?:en fazla )?" + MONEY + r"(?: bütçem var| bütçeyle)?[,]? " + ITEM
                         + r"(?: bul| istiyorum)?[.!]?", text)
    if not match:
        match = re.fullmatch(ITEM + r"(?: bul| istiyorum)?,? (?:bütçem|en fazla) " + MONEY + r"[.!]?", text)
    if not match or match["product"] not in PRODUCT_NAMES:
        raise UsageError("Expected one request such as 'Find me a size M hoodie for up to 50 PLN'")
    return PRODUCT_NAMES[match["product"]], match["size"].upper(), *request_budget(match)


def build(args: argparse.Namespace, root: Path) -> list[list[str]]:
    """The commands a subcommand runs, in order. Validation happens here, before anything starts."""
    if args.command == "check":
        return [script(root, "check.py", args.market)]
    if args.command == "run":
        product, size, budget, market = args.product, args.size, args.budget, args.market
        if args.request_model and (args.request is None or args.dry_run):
            raise UsageError("--request-model needs --request and cannot run in offline dry-run mode")
        if args.request is not None:
            if size or budget is not None or args.purchase or args.model:
                raise UsageError("Requests are quote-only and already specify size and budget")
            product, size, budget, inferred = parse_request(args.request, args.request_model)
            if market and market != inferred:
                raise UsageError("Request currency does not match market")
            market = inferred
        if bool(product) != bool(size):
            raise UsageError("Use --product and --size together, without --sku")
        if args.sku is not None and not SKU.fullmatch(args.sku):
            raise UsageError(f"Unknown fixture SKU {repr(args.sku)}; expected AR-001-S to AR-060-L")
        if budget is None or not 0 < budget <= 10**8:
            raise UsageError("Budget is in minor units and must be between 1 and 100000000")
        cmd = script(root, "run.py", args.store, args.sku or "auto", str(budget), "--market", market or "PL",
                     "--steps", str(args.steps), "--seconds", str(args.seconds))
        if product:
            cmd += ["--product", product, "--size", size]
        if args.run_id:
            cmd += ["--run-id", str(args.run_id)]
        if args.model:
            cmd += ["--model", args.model]
        if args.purchase:
            cmd.append("--purchase")
        return [cmd]
    if args.command == "suite":
        cmd = script(root, "suite.py", str(args.file or root / "sandbox" / "scenarios.yaml"))
        if args.purchase:
            cmd.append("--purchase")
        return [cmd]
    if args.command == "compare":
        return [script(root, "ab.py", args.market, args.mode, "--purchase")]
    if args.command == "report":
        if not args.rest:
            raise UsageError("report needs the report.py options, e.g. --out DIR --source RESULTS TRACES")
        return [script(root, "report.py", *args.rest)]
    if args.command == "selftest":
        suites = [[sys.executable, "-B", "-m", "unittest", "discover", "-s", str(root / "sandbox"),
                   "-p", "test_*.py", "-t", str(root / "sandbox")]]
        if (root / "tests").is_dir():
            suites.append([sys.executable, "-B", "-m", "unittest", "discover", "-s", str(root / "tests"),
                           "-p", "test_*.py", "-t", str(root / "tests")])
        return suites
    raise UsageError(f"Unknown command {args.command}")


def compile_sources(root: Path) -> list[str]:
    """Syntax errors in any sandbox script, without writing bytecode files."""
    errors = []
    for path in sorted((root / "sandbox").glob("*.py")):
        try:
            compile(path.read_text(encoding="utf-8"), str(path), "exec")
        except SyntaxError as exc:
            errors.append(f"{path.name}:{exc.lineno}: {exc.msg}")
    return errors


def doctor(root: Path, market: str) -> int:
    """Read-only checks that the sandbox can take a run. Never prints secret values."""
    checks = [
        ("Python 3.10 or newer", sys.version_info >= (3, 10)),
        ("PyYAML installed", importlib.util.find_spec("yaml") is not None),
        ("docker on PATH", shutil.which("docker") is not None),
        (".git/ar.env present (not read)", (root / ".git" / "ar.env").is_file()),
    ]
    if shutil.which("docker"):
        try:
            result = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True,
                                    text=True, timeout=15, check=False)
            running = set(result.stdout.split())
        except (OSError, subprocess.SubprocessError):
            running = set()
        checks += [(f"container {name} running", name in running) for name in CONTAINERS]
    for label, ok in checks:
        print(("ok       " if ok else "missing  ") + label)
    if not all(ok for _, ok in checks):
        print("Fix the missing items first; see sandbox/README.md", file=sys.stderr)
        return 2
    return subprocess.run(script(root, "check.py", market), cwd=root, check=False).returncode


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agentready", description="Measure whether a shopping agent can buy "
                                "the right item, within budget, from a WooCommerce test store.")
    p.add_argument("--dry-run", action="store_true", help="print the commands instead of running them")
    sub = p.add_subparsers(dest="command", required=True)

    storefront = sub.add_parser("public", help="read public storefront metadata on an authorized host")
    storefront.add_argument("--html", metavar="FILE", help="create a new English HTML report")

    def live(name: str, help_text: str) -> argparse.ArgumentParser:
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("--profile", choices=("local", "staging") if name in ("check", "run") else PROFILES, default="local",
                         help="target environment (staging is read-only)")
        return cmd

    doc = live("doctor", "check prerequisites and the sandbox (read-only)")
    doc.add_argument("--market", choices=MARKETS, default="PL")
    chk = live("check", "read-only catalogue, cart and UCP preflight")
    chk.add_argument("--market", choices=MARKETS, default="PL")
    run = live("run", "one bounded checkout; quotes only unless --purchase")
    run.add_argument("--store", choices=("A", "B"), required=True)
    target = run.add_mutually_exclusive_group(required=True)
    target.add_argument("--sku")
    target.add_argument("--request", help="English shopping request, quote only")
    target.add_argument("--product", choices=("Tee", "Hoodie", "Jacket", "Sweater", "Vest", "Shirt"))
    run.add_argument("--size", choices=("S", "M", "L"))
    run.add_argument("--budget", type=int, help="tax-inclusive budget in minor units")
    run.add_argument("--market", choices=MARKETS)
    run.add_argument("--request-model", choices=MODELS, help="local Ollama for flexible English requests")
    run.add_argument("--model", choices=MODELS, help="local Ollama model for the buy-or-stop decision")
    run.add_argument("--purchase", action="store_true", help="complete one mock-paid order; consumes stock")
    run.add_argument("--steps", type=int, choices=range(1, 17), default=16, metavar="1-16")
    run.add_argument("--seconds", type=int, choices=range(1, 91), default=90, metavar="1-90")
    run.add_argument("--run-id", type=uuid.UUID)
    suite = live("suite", "the YAML scenarios, once each, without a model")
    suite.add_argument("file", nargs="?", type=Path)
    suite.add_argument("--purchase", action="store_true", help="allow scenarios that complete an order")
    cmp_ = live("compare", "the paired checkout cases for one market (Day 66)")
    cmp_.add_argument("--market", choices=MARKETS, default="PL")
    cmp_.add_argument("--mode", choices=("baseline", "guarded"), required=True)
    cmp_.add_argument("--purchase", action="store_true", required=True,
                      help="required: the cases complete mock orders and consume stock")
    sub.add_parser("report", help="JSON and HTML readiness report; every option is passed to report.py")
    sub.add_parser("selftest", help="offline tests and a syntax check of every sandbox script")
    return p


def main(argv: list[str] | None = None) -> int:
    cli = parser()
    args, extra = cli.parse_known_args(argv)
    if args.command == "report":
        args.rest = extra  # report.py validates its own options
    elif extra:
        cli.error("unrecognized arguments: " + " ".join(extra))
    if args.command == "public":
        from . import public

        return public.check(args.dry_run, args.html)
    try:
        root = find_root(Path(os.getcwd()))
        if getattr(args, "profile", None) == "staging":
            from . import staging

            if args.command == "check":
                return staging.check(root, args.market, dry_run=args.dry_run)
            if (args.store != "A" or not SKU.fullmatch(args.sku or "") or args.size
                    or args.purchase or args.model or args.request_model or args.run_id
                    or args.steps < 2 or args.seconds != 90 or not 0 < (args.budget or 0) <= 10**8):
                raise UsageError("Staging supports only Store A fixture SKU and budget, read-only")
            return staging.check(root, args.market or "PL", args.sku, args.budget, args.dry_run)
        commands = [] if args.command == "doctor" else build(args, root)
    except UsageError as exc:
        print(f"agentready: {exc}", file=sys.stderr)
        return 2
    if args.dry_run:
        for cmd in commands or [["doctor", args.market]]:
            print(" ".join(cmd))
        return 0
    if args.command == "doctor":
        return doctor(root, args.market)
    if args.command == "selftest":
        errors = compile_sources(root)
        for error in errors:
            print(f"syntax error: {error}", file=sys.stderr)
        if errors:
            return 1
    for cmd in commands:
        status = subprocess.run(cmd, cwd=root, check=False).returncode
        if status != 0:
            return status
    return 0


if __name__ == "__main__":
    sys.exit(main())
