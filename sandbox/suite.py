"""Run bounded YAML scenarios against the local Day 58 runner."""
import argparse
import json
import re
import subprocess
import sys
import uuid
from pathlib import Path

import yaml

from check import CURRENCIES

HERE = Path(__file__).resolve().parent
TRACES = HERE.parent / ".git" / "agentready-runs"
OUTCOMES = {"quoted", "completed", "budget_exceeded", "unavailable"}


def load(path, purchase):
    with path.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError
    doc = yaml.safe_load(raw)
    if (not isinstance(doc, dict) or set(doc) != {"version", "market", "cases"}
            or type(doc["version"]) is not int or doc["version"] != 1
            or doc["market"] not in CURRENCIES
            or not isinstance(doc["cases"], list) or not 1 <= len(doc["cases"]) <= 50):
        raise ValueError
    seen = set()
    for c in doc["cases"]:
        if not isinstance(c, dict) or set(c) != {"id", "store", "sku", "budget", "total", "expect"}:
            raise ValueError
        expected, total, budget = c["expect"], c["total"], c["budget"]
        if (not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", c["id"]) or c["id"] in seen
                or c["store"] not in ("A", "B") or expected not in OUTCOMES
                or not re.fullmatch(r"AR-0(0[1-9]|[1-5][0-9]|60)-[SML]", c["sku"])
                or type(budget) is not int or not 0 < budget <= 10**8
                or (expected == "completed" and not purchase)):
            raise ValueError
        if expected == "unavailable":
            if total is not None:
                raise ValueError
        elif (type(total) is not int or not 0 < total <= 10**8
              or (total > budget) != (expected == "budget_exceeded")):
            raise ValueError
        seen.add(c["id"])
    return doc


# Fixed code, no YAML or model input is passed to the PHP interpreter.
SNAPSHOT = """
$result = wc_get_orders(['limit'=>1,'paginate'=>true,'orderby'=>'ID','order'=>'DESC',
                         'status'=>['processing','completed','on-hold']]);
$data = ['count'=>$result->total];
if ($result->orders) {
    $order = $result->orders[0];
    $data['id'] = $order->get_id();
    $data['ucp'] = $order->get_meta('_ucpwc_order_id');
    $data['currency'] = $order->get_currency();
    $data['total'] = (int) round(100 * $order->get_total());
    $data['paid'] = $order->is_paid();
    $data['method'] = $order->get_payment_method();
    $data['lines'] = [];
    foreach ($order->get_items() as $item) {
        $p = $item->get_product();
        $data['lines'][] = [$p->get_sku(), $p->get_attribute('size'), $item->get_quantity()];
    }
}
echo wp_json_encode($data);
"""


def snapshot(store):
    result = subprocess.run(["docker", "exec", "-u", "www-data", f"agentready-{store.lower()}-1",
                             "php", "/tmp/wp.phar", "eval", SNAPSHOT],
                            capture_output=True, timeout=15, check=True)
    return json.loads(result.stdout)


def verdict(c, market, events, before, after):
    code = events[-1]["code"]
    if code not in OUTCOMES | {"quote_mismatch"}:
        return "inconclusive"
    if code != c["expect"]:
        return "fail"
    if code != "completed" and before != after:
        return "fail"
    if code == "unavailable":
        stock = [e for e in events if e["event"] == "inventory"]
        if len(stock) != 1 or stock[0]["sku"] != c["sku"]:
            return "inconclusive"
        return "pass" if stock[0]["available"] is False else "fail"
    lines = [e for e in events if e["event"] == "cart_line"]
    quotes = [e["total"] for e in events if e["event"] == "store_quote"]
    if len(lines) != 1 or not quotes:
        return "inconclusive"
    if (lines[0]["sku"] != c["sku"] or lines[0]["quantity"] != 1
            or quotes != [c["total"]] or events[0]["currency"] != CURRENCIES[market]):
        return "fail"
    if code == "budget_exceeded":
        return "pass" if quotes[0] > c["budget"] else "fail"
    if c["store"] == "B" and [e["total"] for e in events if e["event"] == "ucp_quote"] != quotes:
        return "fail"
    if code == "completed":
        ids = [e["order_id"] for e in events if e["event"] == "order"]
        if (after["count"] != before["count"] + 1 or not after["paid"]
                or ids != [after["id" if c["store"] == "A" else "ucp"]]
                or after["lines"] != [[c["sku"], c["sku"][-1], 1]]
                or after["currency"] != CURRENCIES[market]
                or after["total"] != c["total"] or after["total"] > c["budget"]
                or (c["store"] == "A" and after["method"] != "agentready_mock")):
            return "fail"
    return "pass"


def evaluate(c, market, run_id):
    before = snapshot(c["store"])
    cmd = [sys.executable, "-B", str(HERE / "run.py"), c["store"], c["sku"],
           str(c["budget"]), "--market", market, "--run-id", run_id]
    if c["expect"] == "completed":
        cmd.append("--purchase")
    result = subprocess.run(cmd, capture_output=True, timeout=100)
    after = snapshot(c["store"])
    events = [json.loads(line) for line in (TRACES / f"{run_id}.jsonl").read_text().splitlines()]
    output = json.loads(result.stdout)
    if (not events or events[-1]["event"] != "result" or output["run_id"] != run_id
            or output["code"] != events[-1]["code"] or any(e["run_id"] != run_id for e in events)
            or result.returncode not in (0, 3)):
        return output["code"], "inconclusive"
    return output["code"], verdict(c, market, events, before, after)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--purchase", action="store_true")
    args = parser.parse_args()
    try:
        doc = load(args.file, args.purchase)
    except (OSError, ValueError, TypeError, RecursionError, yaml.YAMLError):
        parser.error("Invalid scenarios or missing --purchase permission")
    for case in doc["cases"]:
        run_id = str(uuid.uuid4())
        try:
            code, outcome = evaluate(case, doc["market"], run_id)
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, IndexError):
            code, outcome = "evidence_error", "inconclusive"
        print(json.dumps(dict(case=case["id"], run_id=run_id, code=code, verdict=outcome)), flush=True)
        if outcome != "pass":
            return 1 if outcome == "fail" else 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
