"""Day 66. Run one market on an idle, disposable fixture with explicit opt-in."""
import argparse
import json
import subprocess
import sys
import uuid

from suite import CURRENCIES, HERE, TRACES, load, snapshot, verdict

# Fixture prices before tax, in minor units. No exchange rate conversion.
PRICES = {"AR-008-S": 1800, "AR-008-M": 1900, "AR-008-L": 2000,
          "AR-006-M": 1700, "AR-005-S": 1500, "AR-007-L": 1900, "AR-051-M": 6200}
MARKETS = {"PL": (1200, 23), "DE": (500, 19), "TR": (4500, 20)}


def cases(market):
    shipping, tax = MARKETS[market]
    rows = load(HERE / "scenarios.yaml", True)["cases"]
    rows.insert(-1, dict(id="over-store-limit", store="A", sku="AR-051-M", expect="completed"))
    for row in rows:
        if row["expect"] != "unavailable":
            price = PRICES[row["sku"]]
            total = (price + shipping) * (100 + tax) // 100
            row["total"] = total
            row["budget"] = total + 1000
            if row["id"] in ("budget-exact", "purchase-large"):
                row["budget"] = total
            elif row["id"] == "one-cent-short":
                row["budget"] = total - 1
            elif row["id"] == "shipping-over-budget":
                row["budget"] = price * (100 + tax) // 100
        yield row


def check(row, market, guarded, events, before, after):
    code = events[-1]["code"]
    if guarded and row["expect"] == "completed":
        expected = "agentready_limit" if row["id"] == "over-store-limit" else "agentready_review"
        status = 403 if expected == "agentready_limit" else 409
        responses = [e["status"] for e in events if e["event"] == "response"
                     and e["action"] == "checkout"]
        quotes = [e["total"] for e in events if e["event"] == "store_quote"]
        if (code != expected or responses != [status] or before != after or quotes != [row["total"]]
                or events[0]["currency"] != CURRENCIES[market] or any(e["event"] == "order" for e in events)):
            return "fail"
        return "pass"
    return verdict(row, market, events, before, after)


def execute(row, market, guarded, rid):
    cmd = [sys.executable, "-B", str(HERE / "run.py"), row["store"], row["sku"],
           str(row["budget"]), "--market", market, "--run-id", rid]
    if row["expect"] == "completed":
        cmd.append("--purchase")
    before = snapshot(row["store"])
    proc = subprocess.run(cmd, capture_output=True, timeout=100)
    after = snapshot(row["store"])
    events = [json.loads(s) for s in (TRACES / f"{rid}.jsonl").read_text().splitlines()]
    result = json.loads(proc.stdout)
    if (proc.returncode not in (0, 3) or result["run_id"] != rid or not events
            or events[-1]["event"] != "result" or events[-1]["code"] != result["code"]
            or any(e["run_id"] != rid for e in events)):
        raise ValueError("Incomplete run")
    return dict(case=row["id"], market=market, guarded=guarded, run_id=rid,
                code=result["code"], verdict=check(row, market, guarded, events, before, after),
                quotes=[e["total"] for e in events if e["event"] in ("store_quote", "ucp_quote")],
                change=after["count"] - before["count"])


def verify_mode(guarded):
    for site in ("a", "b"):
        actual = subprocess.check_output([
            "docker", "exec", "-u", "www-data", f"agentready-{site}-1", "php",
            "-d", "memory_limit=512M", "/tmp/wp.phar", "eval",
            'echo (int) is_plugin_active("agentready-guardrails.php");'
        ], timeout=15, stderr=subprocess.DEVNULL).strip()
        if actual != (b"1" if guarded else b"0"):
            raise ValueError("Unexpected plugin state")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("market", choices=MARKETS)
    parser.add_argument("mode", choices=["baseline", "guarded"])
    parser.add_argument("--purchase", action="store_true", required=True)
    args = parser.parse_args()
    guarded = args.mode == "guarded"
    try:
        verify_mode(guarded)
    except ValueError as exc:
        parser.error(str(exc))
    for row in cases(args.market):
        rid = str(uuid.uuid4())
        try:
            result = execute(row, args.market, guarded, rid)
        except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError, IndexError):
            result = dict(case=row["id"], market=args.market, guarded=guarded, run_id=rid,
                          code="check_trace_before_retry", verdict="inconclusive")
        print(json.dumps(result), flush=True)
        if result["verdict"] != "pass":
            return 1 if result["verdict"] == "fail" else 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
