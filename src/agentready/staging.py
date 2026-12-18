"""Read-only WooCommerce pilot checks. No cookies, credentials, redirects or writes."""
import fcntl
import json
import os
import re
import socket
import time
from http.client import HTTPSConnection, HTTPException
from ipaddress import ip_address


class Refused(Exception):
    pass


def target():
    host = os.getenv("AGENTREADY_STAGING_HOST", "")
    if (os.getenv("AGENTREADY_WRITTEN_PERMISSION") != "yes"
            or host not in os.getenv("AGENTREADY_ALLOWED_HOSTS", "").split(",")
            or len(host) > 253
            or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host)):
        raise Refused("staging_not_authorized")
    return host


class PilotConnection(HTTPSConnection):
    def connect(self):
        # Pin the checked address for this connection while retaining hostname verification.
        addresses = socket.getaddrinfo(self.host, 443, type=socket.SOCK_STREAM)
        if not addresses:
            raise Refused("unresolved_host")
        for entry in addresses:
            ip = ip_address(entry[4][0])
            if not ip.is_global or ip.is_multicast or getattr(ip, "ipv4_mapped", None):
                raise Refused("non_public_address")
        with socket.create_connection(addresses[0][4][:2], timeout=self.timeout) as raw:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)


def read(host, path, lock):
    # Serialize request starts across CLI processes sharing this clone.
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        lock.seek(0)
        delay = float(lock.read(32) or 0) + 1 - time.time()
        if delay > 1:
            raise Refused("clock_changed")
        if delay > 0:
            time.sleep(delay)
        lock.seek(0)
        lock.truncate()
        lock.write(str(time.time()))
        lock.flush()
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
    conn = PilotConnection(host, timeout=10)
    try:
        conn.request("GET", "/wp-json/wc/store/v1/" + path, headers={"Accept": "application/json"})
        response = conn.getresponse()
        if response.status != 200 or response.getheader("X-AgentReady-Environment") != "staging":
            raise Refused("staging_not_confirmed")
        raw = response.read(262145)
        if len(raw) > 262144:
            raise Refused("response_too_large")
        return json.loads(raw)
    finally:
        conn.close()


def check(root, market, sku=None, budget=None, dry_run=False):
    try:
        host = target()
        if dry_run:
            print("staging GET cart" + (" and variation" if sku else "") + " (offline)")
            return 0
        currency = {"PL": "PLN", "DE": "EUR", "TR": "TRY"}[market]
        with (root / ".git" / "agentready-staging-rate").open("a+") as lock:
            cart = read(host, "cart", lock)
            if cart["payment_methods"] != ["agentready_mock"] or cart["items"] != []:
                raise Refused("unsafe_cart")
            if cart["totals"]["currency_code"] != currency:
                raise Refused("wrong_currency")
            if sku:
                rows = read(host, f"products?sku={sku}&type=variation&per_page=2", lock)
                if len(rows) != 1 or rows[0]["sku"] != sku or rows[0]["is_in_stock"] is not True:
                    raise Refused("unavailable")
                prices = rows[0]["prices"]
                if (prices["currency_code"] != currency or prices["currency_minor_unit"] != 2
                        or not re.fullmatch("[1-9][0-9]{0,8}", prices["price"])):
                    raise Refused("invalid_price")
                if int(prices["price"]) > budget:
                    raise Refused("budget_exceeded")
        print(json.dumps({"code": "catalogue_only" if sku else "preflight_ok", "currency": currency}))
        return 0
    except Refused as exc:
        print(json.dumps({"code": str(exc)}))
        return 3
    except (OSError, HTTPException, ValueError, TypeError, KeyError, IndexError, RecursionError):
        print(json.dumps({"code": "staging_unavailable"}))
        return 4
