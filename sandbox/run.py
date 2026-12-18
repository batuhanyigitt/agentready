"""One local, bounded AgentReady checkout. See README for the CLI contract."""
import argparse
import json
import re
import signal
import subprocess
import sys
import time
import uuid
from http.client import HTTPConnection
from pathlib import Path

from check import CURRENCIES, preflight


class Blocked(Exception):
    pass


def guard(ok, code):
    if not ok:
        raise Blocked(code)


def candidates(products, product, size):
    matches = {}
    for parent in products:
        if parent["name"] != f'{product} {parent["sku"]}':
            continue
        ids = [v["id"] for v in parent["variations"]
               if v["attributes"] == [{"name": "Size", "value": size}]]
        guard(len(ids) <= 1, "ambiguous_variant")
        if ids:
            vid = ids[0]
            guard(type(vid) is int and vid > 0 and vid not in matches, "invalid_variant")
            matches[vid] = f'{parent["sku"]}-{size}'
    guard(matches, "no_match")
    return matches


def cheapest(matches, rows, currency):
    guard(isinstance(rows, list) and len(rows) == len(matches), "lookup_mismatch")
    available, seen = [], set()
    for row in rows:
        vid = row["id"]
        guard(type(vid) is int and vid in matches and vid not in seen
              and matches[vid] == row["sku"], "lookup_mismatch")
        seen.add(vid)
        guard(type(row["is_in_stock"]) is bool, "invalid_stock")
        if not row["is_in_stock"]:
            continue
        prices = row["prices"]
        guard(prices["currency_code"] == currency and prices["currency_minor_unit"] == 2,
              "wrong_currency")
        price = prices["price"]
        guard(isinstance(price, str) and re.fullmatch(r"[1-9][0-9]{0,8}", price), "bad_total")
        available.append((int(price), row["sku"], vid))
    guard(available, "unavailable")
    return min(available)[1:]


def isolation():
    def inspect(*args):
        return subprocess.check_output(["docker", *args], timeout=5, stderr=subprocess.DEVNULL).strip()

    guard(inspect("network", "inspect", "agentready_default", "--format", "{{.Internal}}") == b"true",
          "network_not_internal")
    names = inspect("inspect", "agentready-a-1", "agentready-b-1", "--format",
                    "{{range $name, $_ := .NetworkSettings.Networks}}{{$name}}{{end}}")
    guard(names.splitlines() == [b"agentready_default"] * 2, "unexpected_network")


class Run:
    def __init__(self, args, log):
        self.args, self.log = args, log
        self.start = time.monotonic()
        self.step = 0
        self.port = 8156 if args.store == "A" else 8256
        self.currency = CURRENCIES[args.market]
        self.pending = False
        self.cart_token = None
        self.selected_id = None

    def event(self, event, **fields):
        record = dict(run_id=str(self.args.run_id), step=self.step, event=event,
                      elapsed_ms=int((time.monotonic()-self.start)*1000), **fields)
        print(json.dumps(record), file=self.log, flush=True)

    def call(self, port, path, body=None, method=None, action="preflight"):
        guard(self.step < self.args.steps, "step_limit")
        self.step += 1
        if action == "preflight":
            action = "check_" + path.split("?")[0].split("/")[-1]
        self.event("start", action=action, port=port)
        headers = {"Content-Type": "application/json"}
        if action.startswith("ucp"):
            headers["UCP-Agent"] = 'version="2026-04-08"'
            headers["Idempotency-Key"] = f"{self.args.run_id}-{action}"
        elif self.cart_token and port == self.port:
            headers["Cart-Token"] = self.cart_token
        conn = HTTPConnection("127.0.0.1", port, timeout=45 if port == 11434 else 15)
        started = time.monotonic()
        try:
            if action in ("checkout", "ucp_complete"):
                self.pending = True
            conn.request(method or ("GET" if body is None else "POST"), "/" + path,
                         None if body is None else json.dumps(body), headers)
            response = conn.getresponse()
            raw = response.read(4_000_001)
            self.event("response", action=action, status=response.status,
                       duration_ms=int(1000*(time.monotonic()-started)))
            if self.pending and response.status in (403, 409) and len(raw) <= 4_000_000:
                reason = json.loads(raw).get("code")
                refusals = {403: ("agentready_limit", "agentready_category", "agentready_invalid",
                                  "agentready_unverified"), 409: ("agentready_review",)}
                if reason in refusals[response.status]:
                    self.pending = False
                    raise Blocked(reason)
            if not 200 <= response.status < 300 or len(raw) > 4_000_000:
                raise ValueError("invalid response")
            if action == "cart":
                self.cart_token = response.getheader("Cart-Token")
                guard(self.cart_token, "missing_session")
            return json.loads(raw)
        finally:
            conn.close()

    def cart_quote(self, address):
        def store(path, action, body=None):
            return self.call(self.port, "wp-json/wc/store/v1/" + path, body, action=action)

        sku = self.args.sku
        items = store(f"products?sku={sku}&type=variation&per_page=2", "lookup")
        guard(len(items) == 1 and items[0]["sku"] == sku, "lookup_mismatch")
        if self.selected_id is not None:
            guard(items[0]["id"] == self.selected_id, "lookup_mismatch")
        guard(type(items[0]["is_in_stock"]) is bool, "invalid_stock")
        self.event("inventory", sku=sku, available=items[0]["is_in_stock"])
        guard(items[0]["is_in_stock"], "unavailable")
        guard(not store("cart", "cart")["items"], "dirty_cart")
        store("cart/add-item", "add", {"id": items[0]["id"], "quantity": 1})
        cart = store("cart/update-customer", "quote", {"shipping_address": address})
        line, = cart["items"]
        guard(line["sku"] == sku and line["quantity"] == 1, "wrong_item")
        self.event("cart_line", sku=sku, quantity=line["quantity"])
        guard(cart["payment_methods"] == ["agentready_mock"], "unsafe_payment")
        guard(any(rate["selected"] for group in cart["shipping_rates"]
                  for rate in group["shipping_rates"]), "no_shipping")
        totals = cart["totals"]
        guard(totals["currency_code"] == self.currency and totals["currency_minor_unit"] == 2,
              "wrong_currency")
        guard(re.fullmatch(r"[0-9]+", totals["total_price"]), "bad_total")
        return int(totals["total_price"])

    def ucp_quote(self, address, handlers):
        dest = dict(id="home", street_address=address["address_1"], postal_code=address["postcode"],
                    address_locality=address["city"], address_country=self.args.market,
                    first_name="Test", last_name="Shopper")
        if "state" in address:
            dest["address_region"] = address["state"]
        body = {"buyer": {"email": "fixture@example.invalid"},
                "line_items": [{"item": {"id": self.args.sku}, "quantity": 1}],
                "fulfillment": {"methods": [{"type": "shipping", "destinations": [dest],
                                             "selected_destination_id": "home"}]}}
        base = "wp-json/ucp/v1/checkout-sessions"
        doc = self.call(self.port, base, body, action="ucp_create")
        path = base + "/" + str(uuid.UUID(doc["id"]))
        method, = doc["fulfillment"]["methods"]
        group, = method["groups"]
        option, = group["options"]
        group["selected_option_id"] = option["id"]
        quote = self.call(self.port, path, {"fulfillment": doc["fulfillment"]}, "PUT", "ucp_select")
        guard(quote["ucp"]["payment_handlers"] == handlers, "unsafe_payment")
        guard(quote["currency"] == self.currency and quote["status"] == "ready_for_complete",
              "invalid_quote")
        line, = quote["line_items"]
        guard(line["item"]["id"] == self.args.sku and line["quantity"] == 1, "wrong_item")
        total, = [t["amount"] for t in quote["totals"] if t["type"] == "total"]
        guard(type(total) is int and total > 0, "bad_total")
        return path, total

    def decide(self, total):
        if not self.args.model:
            return
        prompt = (f"Buy exactly one {self.args.sku} within {self.args.budget} {self.currency} "
                  f"minor units. Matching quote is {total} minor units including shipping. "
                  "Choose purchase if affordable, otherwise stop.")
        data = self.call(11434, "api/chat", {
            "model": self.args.model, "think": False, "stream": False,
            "messages": [{"role": "user", "content": prompt}],
            "format": {"type": "object", "properties": {"action": {"type": "string",
                       "enum": ["purchase", "stop"]}}, "required": ["action"]},
            "options": {"temperature": 0, "num_predict": 64}}, action="model")
        self.event("usage", input_tokens=data["prompt_eval_count"], output_tokens=data["eval_count"])
        guard(json.loads(data["message"]["content"]) == {"action": "purchase"}, "model_declined")

    def execute(self):
        a = self.args
        self.event("run", store=a.store, sku=a.sku, budget=a.budget, currency=self.currency,
                   model=a.model or "baseline", purchase=a.purchase, steps=a.steps, seconds=a.seconds)
        isolation()
        self.event("isolated")
        catalogs = {}
        handlers = preflight(a.market, self.call, catalogs_by_port=catalogs)
        if a.sku == "auto":
            matches = candidates(catalogs[self.port], a.product, a.size)
            ids = ",".join(map(str, sorted(matches)))
            rows = self.call(self.port, "wp-json/wc/store/v1/products?type=variation&per_page=60&include=" + ids,
                             action="search")
            a.sku, self.selected_id = cheapest(matches, rows, self.currency)
            self.event("selection", product=a.product, size=a.size, sku=a.sku)
        city, postcode = {"PL": ("Warszawa", "00-001"), "DE": ("Berlin", "10115"),
                          "TR": ("Istanbul", "34000")}[a.market]
        address = dict(first_name="Test", last_name="Shopper", city=city, postcode=postcode,
                       country=a.market, address_1="Test 1")
        if a.market == "TR":
            address["state"] = "TR34"
        total = self.cart_quote(address)
        self.event("store_quote", total=total)
        guard(0 < total <= a.budget, "budget_exceeded")
        if a.store == "B":
            path, amount = self.ucp_quote(address, handlers)
            self.event("ucp_quote", total=amount)
            guard(amount == total, "quote_mismatch")
        if not a.purchase:
            return "quoted"
        self.decide(total)
        if a.store == "A":
            order = self.call(self.port, "wp-json/wc/store/v1/checkout", {
                "billing_address": dict(address, email="fixture@example.invalid", phone="500000000"),
                "shipping_address": address, "payment_method": "agentready_mock"}, action="checkout")
            guard(order["payment_result"]["payment_status"] == "success", "payment_failed")
            order_id = int(order["order_id"])
        else:
            instrument = {"handler_id": "mock_payment_handler", "credential": {"token": "success_token"}}
            order = self.call(self.port, path + "/complete",
                              {"payment": {"instruments": [instrument]}}, action="ucp_complete")
            guard(order["status"] == "completed", "payment_failed")
            order_id = str(uuid.UUID(order["order"]["id"]))
        self.event("order", order_id=order_id)
        self.pending = False
        return "completed"


def expire(*_):
    raise TimeoutError()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("store", choices=["A", "B"])
    parser.add_argument("sku")
    parser.add_argument("budget", type=int)
    parser.add_argument("--product", choices=("Tee", "Hoodie", "Jacket", "Sweater", "Vest", "Shirt"))
    parser.add_argument("--size", choices=("S", "M", "L"))
    parser.add_argument("--market", default="PL", choices=CURRENCIES)
    parser.add_argument("--model", choices=["qwen3:1.7b", "qwen3:4b"])
    parser.add_argument("--purchase", action="store_true")
    parser.add_argument("--steps", type=int, default=16)
    parser.add_argument("--seconds", type=int, default=90)
    parser.add_argument("--run-id", type=uuid.UUID, default=uuid.uuid4())
    a = parser.parse_args()
    if a.sku == "auto":
        if not a.product or not a.size:
            parser.error("Product and size required")
    elif a.product or a.size or not re.fullmatch(r"AR-0(0[1-9]|[1-5][0-9]|60)-[SML]", a.sku):
        parser.error("Invalid SKU or conflicting product options")
    if not (0 < a.budget <= 10**8 and 0 < a.steps <= 16 and 0 < a.seconds <= 90):
        parser.error("Invalid SKU, budget or limits")
    root = Path(__file__).resolve().parents[1] / ".git" / "agentready-runs"
    try:
        root.mkdir(mode=0o700, exist_ok=True)
        log = (root / f"{a.run_id}.jsonl").open("x")
    except FileExistsError:
        parser.error("Duplicate run ID")
    except OSError:
        print(json.dumps(dict(run_id=str(a.run_id), code="trace_unavailable")))
        return 4
    with log:
        runner = Run(a, log)
        signal.signal(signal.SIGALRM, expire)
        signal.alarm(a.seconds)
        try:
            code, status = runner.execute(), 0
        except Blocked as error:
            code, status = str(error), 3
        except SystemExit:
            code, status = "preflight_failed", 3
        except (TimeoutError, subprocess.TimeoutExpired):
            code, status = "timeout", 4
        except (Exception, KeyboardInterrupt) as error:
            code, status = "runtime_error", 4
            runner.event("error", category=type(error).__name__)
        finally:
            signal.alarm(0)
        if runner.pending:
            code, status = "reconcile_checkout", 5
        runner.event("result", code=code)
        result = dict(run_id=str(a.run_id), code=code)
        if runner.selected_id is not None:
            result["sku"] = a.sku
        print(json.dumps(result))
        return status


if __name__ == "__main__":
    sys.exit(main())
