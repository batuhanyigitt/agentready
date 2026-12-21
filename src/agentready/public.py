"""Read-only signals, not a checkout or protocol conformance test."""
import asyncio
import json
import re
from html import escape

from . import staging

PATHS = {
    "store_api": "/wp-json/",
    "ucp": "/.well-known/ucp",
    "product": "/wp-json/wc/store/v1/products?per_page=1",
}


def evaluate(name, body):
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return "invalid_json"
    if name == "store_api":
        namespaces = data.get("namespaces") if isinstance(data, dict) else None
        valid = isinstance(namespaces, list) and "wc/store/v1" in namespaces
    elif name == "ucp":
        profile = data.get("ucp") if isinstance(data, dict) else None
        valid = (isinstance(profile, dict) and isinstance(profile.get("version"), str)
                 and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", profile["version"]))
    else:
        if data == []:
            return "empty_catalog"
        if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
            return "invalid_data"
        item = data[0]
        prices = item.get("prices")
        valid = (type(item.get("id")) is int and item["id"] > 0
                 and isinstance(item.get("name"), str) and item["name"].strip()
                 and isinstance(item.get("is_in_stock"), bool)
                 and isinstance(prices, dict) and isinstance(prices.get("price"), str)
                 and re.fullmatch(r"[0-9]+", prices["price"])
                 and isinstance(prices.get("currency_code"), str)
                 and re.fullmatch(r"[A-Z]{3}", prices["currency_code"]))
    return "ok" if valid else "invalid_data"


async def scan(host, read):
    results = {}
    for name, path in PATHS.items():
        code, body = await read("https://" + host + path)
        results[name] = evaluate(name, body) if code == "ok" else code
    return results


def render(host, results):
    labels = {
        "store_api": ("Store API", "Check that the REST index advertises wc/store/v1."),
        "ucp": ("UCP profile", "Check the public UCP document and its version field."),
        "product": ("Product sample", "Check the first product’s ID, name, stock flag, price and currency."),
    }
    passed = sum(code == "ok" for code in results.values())
    cards = []
    for key, path in PATHS.items():
        title, action = labels[key]
        code = results[key]
        if code == "ok":
            action = "Passed"
        elif code in {"timeout", "network_error"}:
            action = "Retry after checking connectivity. This result is inconclusive."
        elif code == "empty_catalog":
            action = "No public products were returned. Confirm that a product is published."
        cards.append(f'<section><h2>{title}</h2><code>GET {path}</code>'
                     f'<p><strong>{escape(code)}</strong> · {action}</p></section>')
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AgentReady · {escape(host)}</title>
<style>
body{{max-width:760px;margin:auto;padding:4vw;background:#f4f7f8;color:#183346;
font:16px/1.55 system-ui;overflow-wrap:anywhere}}
header,section{{padding:20px;border-radius:12px;background:white;margin-bottom:12px;break-inside:avoid}}
header{{background:#102e41;color:white}}h1,h2,p{{margin:6px 0}}h2{{font-size:20px}}
strong{{color:#12586a}}code{{font-size:14px}}
</style><header>AGENTREADY / STOREFRONT CHECKS<h1>{escape(host)}</h1>
{passed} of {len(PATHS)} checks passed</header>
{''.join(cards)}
<footer>Read-only snapshot. Checkout, payments and full protocol compliance were not tested.</footer></html>"""


def check(dry_run, html=None):
    try:
        host = staging.target()
    except staging.Refused:
        print(json.dumps({"code": "not_authorized"}))
        return 2
    if dry_run:
        for path in PATHS.values():
            print("GET " + path + " (offline)")
        return 0
    try:
        from agentready_cloud.client import read_public
    except ImportError:
        print(json.dumps({"code": "cloud_client_required"}))
        return 2
    results = asyncio.run(scan(host, read_public))
    if html:
        try:
            with open(html, "x", encoding="utf-8") as report:
                report.write(render(host, results))
        except OSError:
            print(json.dumps({"version": 1, "checks": results, "code": "report_write_failed"}))
            return 2
    print(json.dumps({"version": 1, "checks": results}))
    return 0 if all(value == "ok" for value in results.values()) else 1
