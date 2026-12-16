"""Read-only HTTP checks for the currently selected sandbox market."""
import json
import sys
from urllib.request import urlopen


def read(port, path):
    with urlopen(f"http://127.0.0.1:{port}/{path}", timeout=20) as response:
        return json.load(response)


currency = {"PL": "PLN", "DE": "EUR", "TR": "TRY"}[sys.argv[1]]
catalogs = []
for port in (8156, 8256):
    products = read(port, "wp-json/wc/store/v1/products?per_page=100")
    assert len(products) == 60
    assert {p["sku"] for p in products} == {f"AR-{i:03d}" for i in range(1, 61)}
    assert all(len(p["variations"]) == 3 for p in products)
    assert all(p["prices"]["currency_code"] == currency for p in products)
    catalogs.append({p["sku"]: p["prices"] for p in products})
    cart = read(port, "wp-json/wc/store/v1/cart")
    assert cart["payment_methods"] == ["agentready_mock"]
    assert cart["totals"]["currency_code"] == currency
assert catalogs[0] == catalogs[1]
profile = read(8256, ".well-known/ucp")["ucp"]
assert profile["version"] == "2026-04-08"
assert "mock_payment_handler" in str(profile)
assert "google_pay" not in str(profile)
print(currency, "catalogs, carts and UCP discovery OK")
