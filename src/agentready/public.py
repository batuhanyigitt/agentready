"""Read-only signals, not a checkout or protocol conformance test."""
import asyncio
import json
import re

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


def check(dry_run):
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
    print(json.dumps({"version": 1, "checks": results}))
    return 0 if all(value == "ok" for value in results.values()) else 1
