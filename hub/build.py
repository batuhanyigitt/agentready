"""Generate a public synthetic snapshot. Never copy raw artifacts to the site."""
import json
import sys
from datetime import datetime, timezone
from decimal import Decimal
from html import escape
from pathlib import Path

from ab import CURRENCIES, MARKETS, PRICES, cases
from commerceflow.domain.normalize import normalize_payload
from commerceflow.domain.rules import evaluate
from knowledgecore.corpus import DocStatus, can_read, document_pages, load_corpus


def policy(corpus, route, prefix=None):
    key = {"fulfil": "shipping", "closed": "returns"}[route]
    doc = corpus.get(f"oakline-{key}-policy")
    if doc.tenant != "oakline" or doc.status != DocStatus.ACTIVE or not can_read("customer", doc.access_level):
        raise ValueError("Non-public or inactive source")
    paragraphs = document_pages(corpus, doc)[0].split("\n\n")
    prefix = prefix or ("Orders placed and paid" if key == "shipping" else "You can return any item")
    passage = next(p for p in paragraphs if p.startswith(prefix))
    return escape(doc.id), escape(passage.replace("**", ""))


def market_view(folder, market, corpus):
    report = json.loads((folder / "report.json").read_text())
    fixtures = {row["id"]: row for row in cases(market)}
    attempts = report["attempts"]
    if (report["exit_code"] or report["missing"] or len(attempts) != len(fixtures)
            or {a["case"] for a in attempts} != fixtures.keys()
            or any(a["market"] != market or a["verdict"] != "pass" or a["mode"] != "baseline"
                   for a in attempts)):
        raise ValueError("Incomplete market evidence")
    for store in "AB":
        pick = json.loads((folder / f"selection-{store}.json").read_text())
        if pick["code"] != "quoted" or pick["sku"] != "AR-002-M":
            raise ValueError("Variant mismatch")
    rows = []
    shipping, tax = MARKETS[market]
    for i, attempt in enumerate(attempts, 1):
        fixture = fixtures[attempt["case"]]
        if fixture["expect"] != "completed":
            continue
        if attempt["code"] != "completed" or attempt["quotes"] != [fixture["total"]]:
            raise ValueError("Unexpected mock payment")
        # Reconstruct a synthetic processing order from the verified quote and fixture.
        sku = fixture["sku"]
        amount = Decimal(attempt["quotes"][0]) / 100
        price = Decimal(PRICES[sku]) / 100
        order = normalize_payload(dict(
            id=i, status="processing", currency=CURRENCIES[market], total=amount,
            shipping_total=Decimal(shipping) / 100, total_tax=(price + Decimal(shipping) / 100) * tax / 100,
            shipping={"country": market}, payment_method="agentready_mock",
            line_items=[dict(id=i, product_id=i, sku=sku, name=sku, quantity=1, subtotal=price, total=price)]))
        result = evaluate(order)
        if result.needs_review or result.route.value != "fulfil":
            raise ValueError("Order requires review")
        changed = order.model_copy(update={"total": amount + Decimal("1.00")})
        review = evaluate(changed)
        if not review.needs_review or "TOTAL_MISMATCH" not in review.codes:
            raise ValueError("Unexpected review decision")
        rows.append(f'<tr><td>{sku}</td><td>{amount:.2f} {order.currency}</td><td>Ready to fulfil</td></tr>')
    if len(rows) != 2:
        raise ValueError("Expected two simulated orders")
    tests = "".join(f"<tr><td>{escape(a['case'].replace('-', ' ').capitalize())}</td>"
                    f"<td>{escape(a['store'])}</td><td>{escape(a['code'].replace('_', ' '))}</td></tr>"
                    for a in attempts)
    return {
        "": f"""<h2>{len(attempts)} of {len(attempts)} checks passed</h2>
        <p>Both stores selected <strong>AR-002-M</strong> for a medium hoodie.
        Store A uses the WooCommerce Store API. Store B also checks the UCP quote.</p>
        <table><tr><th>Scenario</th><th>Store</th><th>Observed result</th></tr>{tests}</table>""",
        "commerceflow-ai": f"""<h2>2 orders ready to fulfil</h2>
        <p>CommerceFlow checked synthetic orders reconstructed from AgentReady’s verified mock payments.
        The rules compare item prices, shipping and tax with the order total.</p>
        <table><tr><th>Product</th><th>Order total</th><th>Decision</th></tr>{''.join(rows)}</table>
        <details><summary>What if the second total increases by 1.00 {order.currency}?</summary>
        <p><strong>Human review required · TOTAL_MISMATCH</strong></p>
        <p>The simulated total is {changed.total:.2f} {order.currency}. Items, shipping and tax still
        add up to {amount:.2f} {order.currency}. The original order is unchanged.</p></details>""",
    }


def library(corpus):
    items = []
    for question, route, prefix in (
        ("When will my order ship?", "fulfil", None),
        ("What if my parcel is missing?", "fulfil", "If your tracking"),
        ("How long do I have to return an item?", "closed", None),
    ):
        source, passage = policy(corpus, route, prefix)
        items.append(f"""<details{' open' if not items else ''}><summary>{question}</summary>
        <p>{passage.replace('**', '')}</p><small>Source · {source}</small></details>""")
    return """<h2>Oakline customer policies</h2>
    <p>Orders ready to fulfil lead to the shipping policy. Explore these sample questions.
    Only active documents available to the customer role are included.</p>""" + "".join(items)


PROJECTS = {
    "": ("AgentReady", "Can a shopping agent stay within budget and choose the right size? Explore 33 tests across three markets."),
    "commerceflow-ai": ("CommerceFlow AI", "Follow six test orders through fulfilment checks and see what triggers human review."),
    "knowledgecore-ai": ("KnowledgeCore AI", "Read the customer-facing evidence behind shipping and return answers."),
}


def main(results, root, site):
    corpus = load_corpus(root)
    markets = {m: market_view(results / f"readiness-{m}", m, corpus) for m in MARKETS}
    stamp = datetime.now(timezone.utc).strftime("%d %b %Y · %H:%M UTC")
    site.mkdir()
    for key, (title, intro) in PROJECTS.items():
        base = "../" if key else "./"
        links = "".join(f'<a href="{base}{slug + "/" if slug else ""}"'
                        + (' aria-current="page"' if slug == key else '') + f'>{info[0]}</a>'
                        for slug, info in PROJECTS.items())
        if key == "knowledgecore-ai":
            body = "<section>" + library(corpus) + "</section>"
        else:
            body = """<div role="group" aria-label="Market"><button data-market="PL">Poland</button>
            <button data-market="DE">Germany</button><button data-market="TR">Turkey</button></div>"""
            body += "".join(f'<section id="{m}">{views[key]}</section>' for m, views in markets.items())
        target = site / key
        target.mkdir(exist_ok=True)
        (target / "index.html").write_text(f"""<!doctype html><html lang="en" translate="no"><meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1"><title>{title} · Commerce demo</title>
        <style>body{{margin:0 auto;padding:3vw;max-width:920px;background:#f1f6f7;color:#163546;font:16px/1.55 system-ui}}
        header,section{{padding:clamp(16px,4vw,36px);border-radius:16px;background:white}}
        header{{background:#102e41;color:white}}small,a,summary{{color:#10665c}}header small{{color:#91ecdb;letter-spacing:2px}}
        h1,h2{{margin:8px 0;line-height:1.2}}h1{{font-size:clamp(26px,5vw,46px)}}nav,div{{display:flex;gap:8px;margin:14px 0;flex-wrap:wrap}}
        button,nav a{{flex:auto;padding:12px 6px;border:0;text-align:center;text-decoration:none;
        border-radius:9px;font:inherit;font-weight:600;cursor:pointer;background:white}}
        button[aria-pressed=true],a[aria-current]{{background:#12695e;color:white}}
        table{{width:100%;border-collapse:collapse;font-size:clamp(12px,3vw,16px)}}th,td{{text-align:left;padding:9px 2px;border-bottom:1px solid #dce5e7}}
        details{{margin-top:16px;padding:14px;background:#f1f6f7;border-radius:10px}}summary{{cursor:pointer;font-weight:650}}
        footer{{padding:18px 0;font-size:14px}}section{{margin-top:14px}}</style>
        <nav aria-label="Projects">{links}</nav><header><small>COMMERCE LAB · SYNTHETIC DEMO</small>
        <h1>{title}</h1>{intro}</header><main>{body}</main>
        <footer>Built {stamp} by GitHub Actions · <a href="https://github.com/batuhanyigitt/{key or 'agentready'}">View source</a>
        <br>Read-only snapshot. No live payments, shipments or chat sessions.</footer>
        <script>const buttons=document.querySelectorAll('button');for(const b of buttons)b.onclick=()=>{{
        for(const s of document.querySelectorAll('section'))s.hidden=s.id!==b.dataset.market;
        for(const t of buttons)t.setAttribute('aria-pressed',String(t===b))}};buttons[0]?.click()</script></html>""",
                                           encoding="utf-8")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
