"""Read-only HTTP checks for the currently selected sandbox market."""
import json
import sys
from urllib.request import urlopen


def read(port, path):
    with urlopen(f"http://127.0.0.1:{port}/{path}", timeout=20) as response:
        return json.load(response)


def require(condition, message):
    if not condition:
        raise SystemExit(message)


CURRENCIES = {"PL": "PLN", "DE": "EUR", "TR": "TRY"}


def preflight(market, read=read, *, catalogs_by_port=None):
    currency = CURRENCIES[market]
    catalogs = []
    for port in (8156, 8256):
        products = read(port, "wp-json/wc/store/v1/products?per_page=100")
        require(len(products) == 60, "Unexpected product count")
        require({p["sku"] for p in products} == {f"AR-{i:03d}" for i in range(1, 61)}, "Unexpected SKUs")
        require(all(len(p["variations"]) == 3 for p in products), "Invalid variations")
        require(all(p["prices"]["currency_code"] == currency for p in products), "Wrong catalog currency")
        if catalogs_by_port is not None:
            catalogs_by_port[port] = products
        catalogs.append({p["sku"]: p["prices"] for p in products})
        cart = read(port, "wp-json/wc/store/v1/cart")
        require(cart["payment_methods"] == ["agentready_mock"], "Only mock payment is allowed")
        require(cart["totals"]["currency_code"] == currency, "Wrong cart currency")
    require(catalogs[0] == catalogs[1], "Catalog prices differ")
    profile = read(8256, ".well-known/ucp")["ucp"]
    version = "2026-04-08"
    require(profile["version"] == version, "Unsupported UCP version")
    expected = {
        "dev.mock.payment_handler": [{
            "id": "mock_payment_handler",
            "name": "mock_payment_handler",
            "version": version,
            "spec": f"https://ucp.dev/{version}/schemas/mock_payment_handler/spec",
            "config": {"mode": "mock"},
        }]
    }
    require(profile.get("payment_handlers") == expected, "Expected only the UCP mock handler")
    return expected


if __name__ == "__main__":
    preflight(sys.argv[1])
    print(CURRENCIES[sys.argv[1]], "catalogs, carts and UCP discovery OK")
