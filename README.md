# AgentReady

Can an AI shopping agent buy the right item, within budget, from your WooCommerce store, without being tricked?

Protocol conformance tests show that a store's API speaks UCP or ACP correctly. They do not show whether an agent
picks the right size, stays within budget after shipping and tax, or follows an instruction hidden in a product
description. AgentReady runs bounded test purchases against two local WooCommerce stores and checks the outcome
against the store's own order data, not against what the agent says it did.

> **Status: in development.** Checkout runs against a local Docker sandbox with synthetic data and mock payments.
> No live store, no real payment. See [what is not built yet](#not-built-yet).

## What it measures today

| Check | Store A: Store API | Store B: UCP plugin | Details |
| --- | --- | --- | --- |
| Variant, budget and stock cases, 3 markets | yes | yes | [scenarios](sandbox/scenarios.yaml) |
| Same price in API, storefront and checkout | yes | yes | `sandbox/consistency.py` |
| Store-side spending limit and human approval | yes | completion blocked | [guardrail results](docs/day-66.md) |
| Instructions hidden in product content (local model) | simulation | simulation | `sandbox/injection.py` |
| JSON and HTML readiness report with linked evidence | yes | yes | `agentready report` |

Design and scope: [ADR-001](docs/adr/001-evaluation-scope.md) · [threat model](docs/threat-model.md) ·
[ecosystem notes](docs/ecosystem.md).

## Quick start

You need Docker, Python 3.10+ and a clone of this repository. The sandbox setup (local passwords, the two stores,
markets) is in [sandbox/README.md](sandbox/README.md).

```bash
python3 -m venv .git/scenario-env
.git/scenario-env/bin/pip install -e .
.git/scenario-env/bin/agentready selftest              # offline: no Docker, no store
.git/scenario-env/bin/agentready doctor --market PL    # read-only: prerequisites and the sandbox
```

With the sandbox running:

```bash
agentready run --store A --request "50 PLN bütçem var, bana M beden bir sweatshirt bul"
agentready run --store A --product Hoodie --size M --budget 5000  # lowest in-stock catalogue price
agentready run --store A --sku AR-008-M --budget 5000            # one quote, no order
agentready suite --purchase                                       # the 10 YAML scenarios; one creates a mock order
agentready compare --market PL --mode baseline --purchase > .git/results.jsonl
agentready report --out .git/report --source .git/results.jsonl .git/agentready-runs
```

`agentready --dry-run <command>` prints what would run without running it. Every command passes the exit codes of
the scripts in `sandbox/` through unchanged.

For quote-only Turkish requests, give one amount and currency (PLN → PL, EUR → DE, TL/TRY → TR),
one size and one product. Examples include `M beden ceket istiyorum, bütçem 28,56 EUR` and
`100 TL S beden tişört bul`. The parser accepts up to two decimal places. It rejects conflicting
markets, unsupported phrases and purchase flags before contacting the store.

With Ollama running locally and Qwen installed, use flexible Turkish phrasing for a quote:

```bash
agentready run --store B --request-model qwen3:1.7b --request "M beden hoodie arıyorum, 30 EUR sınırım var."
```

This sends the request to local Ollama only. Use one explicit supported product, S/M/L and
a numeric amount with currency. The CLI checks the model’s product and size against the text
and computes the budget itself. Model errors stop the run. Offline dry runs do not support this option.

For structured runs use either `--sku` or `--product` with `--size` (S, M, L). Selection uses the lowest in-stock
catalogue price, then SKU for ties. The selected SKU appears in the result. The final budget check
includes shipping and tax. An incomplete candidate response stops the run before adding to cart.

## Safe defaults

- **Local by default.** Checkout uses `local`: the runner connects to 127.0.0.1 and refuses to start unless the
  sandbox network is internal.
- **Mock payment only.** The preflight stops if a store offers any payment method other than the mock gateway.
- **No order unless asked.** Commands quote by default; `--purchase` is needed for anything that creates an order.
- **Bounded local runs.** At most 16 calls and 90 seconds per run, one trace file per run ID, no automatic retries.

## Read-only staging pilot

Obtain written permission first. Set `AGENTREADY_WRITTEN_PERMISSION=yes` to attest to it,
`AGENTREADY_ALLOWED_HOSTS` to a comma-separated list of exact lowercase hostnames and
`AGENTREADY_STAGING_HOST` to one of them. Keep these values outside Git. The attestation
does not verify a document. Only use a dedicated synthetic staging store.

```bash
agentready --dry-run check --profile staging --market PL
agentready check --profile staging --market PL
agentready run --profile staging --store A --sku AR-008-M --budget 5000 --market PL
```

HTTPS GET only on port 443, one request start per second per clone, no redirects.
The Store API must return `X-AgentReady-Environment: staging` on both responses and
an empty cart with only `agentready_mock`. The first GET is needed to verify that header.
A successful check returns `preflight_ok`. A run checks a fixture variation's stock and catalogue
price only (`catalogue_only`), excluding any additional shipping and taxes. No checkout or order.
Exit 2 indicates invalid arguments, 3 a refused check and 4 a transport or response error.

## GitHub Actions

| Workflow | When | What it does |
| --- | --- | --- |
| [`ci`](.github/workflows/ci.yml) | every push and pull request | offline Python tests on 3.10 and 3.12, PHPUnit for the guardrail plugin |
| [`readiness`](.github/workflows/readiness.yml) | manually, per market | checks SKU-free Hoodie M selection on A and B, runs paired checkout cases and uploads the report and selection results |

The readiness workflow fails on a comparison or report error. The local mock plugin now adds WooCommerce
tax to store B’s single-item UCP quote and saved session. The [original results](docs/day-66.md) describe
the unmodified UCP calculation. The runner still blocks mismatched quotes.

## Not built yet

- Unrestricted natural language search. Turkish requests use a limited set of phrases and product names.
- More than 30 scenarios across intent, consistency, attacks and guardrails; five runs per scenario everywhere.
- A hosted model next to the local one.
- An authorized external pilot and full staging checkout tests.
- A licence. One will be chosen before the first release.

## Data and safety

All products, customers and orders are synthetic. Payments go through a local mock gateway; no payment provider is
connected. Local passwords live in `.git/ar.env`, which is never committed.
