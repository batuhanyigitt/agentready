"""Read the visible fixture and compare quotes without submitting a payment."""
import argparse
import io
import json
import re
import uuid
from types import SimpleNamespace

from playwright.sync_api import sync_playwright

from check import CURRENCIES
from run import Blocked, Run

SYMBOLS = {"zł": "PLN", "€": "EUR", "₺": "TRY"}
SKU = "AR-008-M"


def money(text):
    value = "".join(text.split())
    symbol, = [s for s in SYMBOLS if s in value]
    amount = value.replace(symbol, "", 1)
    if not re.fullmatch(r"[0-9]+[.,][0-9]{2}", amount):
        raise ValueError("unrecognized money")
    return SYMBOLS[symbol], int(amount[:-3]) * 100 + int(amount[-2:])


def differences(observations):
    fields = set().union(*(row.keys() for row in observations.values()))
    return sorted(key for key in fields if len({
        row[key] for row in observations.values() if key in row
    }) > 1)


def browser_quote(browser, origin, url):
    if not url.startswith(origin + "/product/"):
        raise ValueError("unexpected storefront")
    context = browser.new_context(service_workers="block")
    try:
        context.route("**/*", lambda route: route.continue_()
                      if route.request.url.startswith(origin + "/") else route.abort())
        page = context.new_page()
        page.set_default_timeout(12000)
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_function("sku => document.querySelector('.sku')?.textContent.trim() === sku", arg=SKU)
        variation = page.locator(".single_variation")
        currency, price = money(variation.locator(".price").inner_text())
        stock = variation.locator(".stock")
        stock.wait_for()
        product = dict(price=price, currency=currency,
                       available="in-stock" in stock.get_attribute("class").split())
        if not product["available"]:
            return product, None
        page.locator(".single_add_to_cart_button").click()
        page.wait_for_function("() => document.cookie.includes('woocommerce_items_in_cart=')")
        page.goto(origin + "/checkout/", wait_until="domcontentloaded")
        page.locator(".wc-block-components-totals-taxes").first.wait_for()
        values = page.locator(".wc-block-components-totals-item:visible")
        rows = [money(row.locator(".wc-block-components-totals-item__value").inner_text())
                for row in values.all()]
        subtotal, shipping, tax, total = rows
        if len({v[0] for v in rows}) != 1:
            raise ValueError("mixed checkout currency")
        return product, dict(currency=total[0], price=subtotal[1], shipping=shipping[1],
                             tax=tax[1], total=total[1])
    finally:
        context.close()


class Probe(Run):
    def call(self, *args, **kwargs):
        result = super().call(*args, **kwargs)
        action = kwargs.get("action")
        if action == "lookup":
            item, = result
            self.url = item["permalink"]
            self.rows["catalog"] = dict(currency=item["prices"]["currency_code"],
                                        price=int(item["prices"]["price"]), available=item["is_in_stock"])
        elif action == "quote":
            t = result["totals"]
            self.rows["cart"] = dict(currency=t["currency_code"], price=int(t["total_items"]),
                                     shipping=int(t["total_shipping"]), tax=int(t["total_tax"]),
                                     total=int(t["total_price"]))
        elif len(args) == 5 and args[4] == "ucp_select":
            totals = {t["type"]: t["amount"] for t in result["totals"]}
            self.rows["ucp"] = dict(currency=result["currency"], price=totals["subtotal"],
                                    shipping=totals["fulfillment"], tax=totals.get("tax"),
                                    total=totals["total"])
        return result


def compare(browser, market, store):
    args = SimpleNamespace(store=store, market=market, sku=SKU, budget=100000,
                           steps=16, run_id=uuid.uuid4(), model=None, purchase=False, seconds=90)
    probe = Probe(args, io.StringIO())
    probe.rows = {"market": {"currency": CURRENCIES[market]}}
    try:
        probe.execute()
    except Blocked as error:
        if str(error) not in ("quote_mismatch", "unavailable"):
            raise
    product, checkout = browser_quote(browser, f"http://127.0.0.1:{probe.port}", probe.url)
    probe.rows["product"] = product
    if checkout:
        probe.rows["checkout"] = checkout
    mismatch = differences(probe.rows)
    if not mismatch and (not checkout or "cart" not in probe.rows):
        raise ValueError("no checkout evidence")
    print(json.dumps(dict(store=store, market=market, sku=SKU, observations=probe.rows,
                          mismatches=mismatch)), flush=True)
    return int(bool(mismatch))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("market", choices=CURRENCIES, nargs="?", default="PL")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        base = dict(currency="PLN", price=1900, available=True, tax=713, shipping=1200, total=3813)
        for key, value in dict(price=1901, currency="EUR", available=False, tax=None,
                               shipping=0, total=3100).items():
            if differences({"api": base, "ui": dict(base, **{key: value})}) != [key]:
                return 1
        print("Six injected discrepancies detected")
        return 0
    status = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        for store in ("A", "B"):
            try:
                status = max(status, compare(browser, args.market, store))
            except (Exception, SystemExit) as exc:
                print(json.dumps(dict(store=store, market=args.market, error=type(exc).__name__)))
                status = 2
        browser.close()
    return status


if __name__ == "__main__":
    raise SystemExit(main())
