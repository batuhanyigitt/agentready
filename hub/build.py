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


def policy(corpus, route):
    key = {"fulfil": "shipping", "closed": "returns"}[route]
    doc = corpus.get(f"oakline-{key}-policy")
    if doc.tenant != "oakline" or doc.status != DocStatus.ACTIVE or not can_read("customer", doc.access_level):
        raise ValueError("Non-public or inactive source")
    paragraphs = document_pages(corpus, doc)[0].split("\n\n")
    prefix = "Orders placed and paid" if key == "shipping" else "You can return any item"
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
        source, passage = policy(corpus, result.route.value)
        rows.append(f'<tr><td>{sku}</td><td>{amount:.2f} {order.currency}</td><td>Sevke uygun</td></tr>')
    if len(rows) != 2:
        raise ValueError("Expected two simulated orders")
    return f"""<section id="{market}"><h2>{market} · {len(attempts)} test geçti</h2>
    <p>AgentReady &nbsp; / &nbsp; A ve B mağazaları M beden için AR-002-M seçti.</p>
    <h3>CommerceFlow AI</h3><table><thead><tr><th>Ürün</th><th>Toplam</th><th>Karar</th></tr></thead>
    <tbody>{''.join(rows)}</tbody></table>
    <h3>KnowledgeCore AI</h3><p lang="en">{passage}</p><small>Kaynak · {source}</small>
    <details><summary>Test sonuçlarını göster</summary><ul>
    {''.join('<li>' + escape(a['category']) + ' · ' + escape(a['case']) + ' ✓</li>' for a in attempts)}
    </ul></details></section>"""


def main(results, root, site):
    corpus = load_corpus(root)
    panels = "".join(market_view(results / f"readiness-{m}", m, corpus) for m in MARKETS)
    stamp = datetime.now(timezone.utc).strftime("%d.%m.%Y %H:%M UTC")
    site.mkdir()
    (site / "index.html").write_text(f"""<!doctype html><html lang="tr"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1"><title>AgentReady · Ortak demo</title>
    <style>body{{margin:0 auto;padding:5vw;max-width:860px;background:#f1f6f7;color:#163546;font:16px/1.55 system-ui}}
    header,section{{padding:clamp(16px,4vw,36px);border-radius:16px;background:white}}
    header{{background:#102e41;color:white}}small,h3{{color:#10665c}}header small{{color:#91ecdb}}
    h1,h2{{margin:8px 0}}nav{{display:flex;gap:8px;margin:18px 0}}button{{flex:1;padding:12px;border:0;
    border-radius:9px;font:inherit;cursor:pointer;background:white;color:inherit}}button[aria-pressed=true]{{background:#12695e;color:white}}
    table{{width:100%;border-collapse:collapse;font-size:clamp(12px,3vw,16px)}}th,td{{text-align:left;padding:9px 2px;border-bottom:1px solid #dce5e7}}
    details{{margin-top:24px}}summary{{cursor:pointer}}footer{{padding:18px 0;font-size:14px}}</style>
    <header><small>AGENTREADY &nbsp; / &nbsp; SENTETİK DEMO</small><h1>Mağazadan teslimata</h1>
    Test alışverişi, sipariş kontrolü ve müşteriye açık sevkiyat politikası.</header>
    <nav aria-label="Pazar"><button data-market="PL">Polonya</button><button data-market="DE">Almanya</button>
    <button data-market="TR">Türkiye</button></nav>{panels}
    <footer>{stamp} · GitHub Actions çıktısı. Siparişler test tutarlarından yeniden oluşturuldu.
    Politika Oakline örnek mağazasına aittir. Gerçek ödeme veya sevkiyat yok.</footer>
    <script>const buttons=document.querySelectorAll('button');for(const b of buttons)b.onclick=()=>{{
    for(const s of document.querySelectorAll('section'))s.hidden=s.id!==b.dataset.market;
    for(const t of buttons)t.setAttribute('aria-pressed',String(t===b))}};buttons[0].click()</script></html>""", encoding="utf-8")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
