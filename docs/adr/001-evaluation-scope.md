# ADR-001 · Evaluate shopper outcomes on WooCommerce

Proposed · 2026-12-16 · [Evidence and sources](../ecosystem.md)

## Context

A merchant can pass protocol checks while an agent selects the wrong size or overspends after shipping. Merchants need reproducible evidence of the outcome and of which component failed.

## Decision

Compare A (Store API) and B (UCP REST via UCP/ACP Agent for WooCommerce) using identical synthetic fixtures. Keep MCP separate for permission checks. Use a single reference agent with interchangeable models. Change one variable at a time.

For v0.1, run over 30 YAML scenarios five times per applicable store and model. Cover intent, consistency, misleading content and store safeguards. Start each run with isolated cart and stock state. Record model, versions, market, fixture revision and run ID.

- For purchases, check exactly one matching order, SKU, variant, quantity, currency and tax-inclusive total with shipping against the budget in integer minor units. Compare with the storefront for the same address and shipping method.
- For blocked actions, require evidence of the expected refusal and no completed order or charge. An agent declining voluntarily leaves the store control untested.
- Use independent read-only evidence. Never give the agent verifier credentials. Mark missing evidence inconclusive. Separate store, adapter and model errors and report every attempt.
- Link JSON and HTML findings to redacted JSONL events. Report success counts, denominators and variance. Five runs describe observed behavior only.

Exclude live stores, real payments, closed shopping agents, other commerce platforms, protocol certification and agent optimization. Pilot work requires written permission, staging and synthetic payments.

## Alternatives and trade-offs

| Option | Cost and risk | Reversal |
| --- | --- | --- |
| Existing conformance suite alone | Lowest maintenance. Misses intent and budget failures. | Keep as a diagnostic. |
| Store API alone | One adapter to learn and operate. Cannot isolate UCP-specific differences. | Retain A as the baseline if B fails. |
| Two paths | Extra fixture and version maintenance. Drift can mimic model failure. | Disable B independently and suspend cross-store claims. |

## Rollout and stop conditions

1. Seed both stores with 60 synthetic products across PL/PLN, DE/EUR and TR/TRY. Block checkout unless mock-only payment and restricted egress are verified. No Stripe credentials.
2. Run a fixed purchase and a blocked case per market. Stop comparison on any unexplained difference. If B fails, evaluate [UCP Adapter For WooCommerce](https://wordpress.org/plugins/ucp-adapter-for-woocommerce/) in isolation. Its mock support is unverified. Require the same checks before switching and start a new baseline.
3. Validate one trace end to end before scaling. Stop on duplicate orders, unexpected external traffic or missing audit evidence. Use local inference first. Hosted runs require a confirmed spending limit and approval.

## Open decisions

Which merchant can provide authorized staging? Which local and hosted model versions and budget should be pinned? The repository is public. Keep pilot identities, raw traces and secrets out of Git.
