# Day 66 · Paired checkout results

The store guard prevented all three above-limit simulated payments. It also
held the three lower quotes for review. No human approval was submitted.
The UCP quote discrepancy persisted in all three markets.

## Results

Each cell represents one run on a synthetic fixture. Amounts use local currency.

| Market | Store cap | A within cap | A above cap | B cart | B UCP | Difference |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| PL / PLN | 50.00 | 38.13 | 91.02 | 38.13 | 31.00 | 7.13 |
| DE / EUR | 40.00 | 28.56 | 79.73 | 28.56 | 24.00 | 4.56 |
| TR / TRY | 100.00 | 76.80 | 128.40 | 76.80 | 64.00 | 12.80 |

| Expected behavior | Baseline | Guarded |
| --- | --- | --- |
| Variant quotes, budget boundaries and unavailable stock | 24/24 | 24/24 |
| A · AR-007-L | 3/3 mock payments | 3/3 HTTP 409 review requests |
| A · AR-051-M | 3/3 mock payments | 3/3 HTTP 403 limit refusals |
| B · AR-008-M quote equality | 0/3 | 0/3 |
| Total expectations met | 30/33 | 30/33 |

The totals measure different expectations. Baseline success includes the
ability to pay above the proposed store limit. Guarded success requires
the corresponding refusal. All six protected records were unpaid and
pending. Only the three within-limit orders had review metadata. Both B
databases had zero orders. The runner stopped before UCP completion, so
these tests give no evidence of a store-side UCP payment refusal.

## Method and limitations

[Runner instructions](../sandbox/README.md) · [Test cases](../sandbox/ab.py)

Two separately seeded Compose projects used the same catalog and mock
payment configuration. The original project was stopped throughout.
Temporary test copies changed project names and the WP-CLI path. The
baseline used the local gateway. Guarded requests used container-local
HTTP with the same Host header because the second gateway could not
start through the project terminal. Proxy behavior was not compared.
The same SKUs were used sequentially across markets. Stock was sufficient
but the baseline purchases reduced it. No model or real charge was involved.

The first TR checkout returned HTTP 400 and left one unpaid draft. WooCommerce
required a province. Adding TR34 for Istanbul to both address representations
resolved the checkout. The table counts only the corrected TR runs. The
initial draft and partial sequence are excluded. Results were reconciled
against 66 local traces and read-only WooCommerce order queries.

Nine offline evidence tests passed. Four PHPUnit tests passed with 17
assertions. Changing the inclusive limit to an exclusive one in a temporary
copy caused the market boundary test to fail. The original code passed.
Outstanding work includes the UCP tax mismatch and human-approved completion.
