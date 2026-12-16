# Local WooCommerce fixtures

Run from the root of a standard Git clone with Docker Compose, Bash, curl, OpenSSL and Python 3. Use a fresh project named agentready. Keep the local database passwords for the life of its volumes.

```bash
(umask 077; set -C; printf 'AR_DB_PASSWORD=%s\nAR_ROOT_PASSWORD=%s\n' "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" > .git/ar.env)
docker compose --env-file .git/ar.env -f sandbox/compose.yaml up -d
bash sandbox/install.sh
python3 sandbox/check.py PL
```

A uses http://127.0.0.1:8156/wp-json/wc/store/v1/cart and B advertises http://127.0.0.1:8256/.well-known/ucp. Both restrict WordPress to an internal network. Only the reverse proxy publishes loopback ports. Use synthetic data only. MCP permission checks should run as ar_shopper via local WP-CLI. Never supply admin credentials to an agent.

Run `bash sandbox/market.sh DE && python3 sandbox/check.py DE` between runs with fresh sessions. PL, DE and TR are sequential configurations. Both stores use the same nominal product prices in each currency, without FX conversion. Synthetic tax and flat shipping are PL 23% / 12, DE 19% / 5 and TR 20% / 45. Changing markets does not reset inventory. Recheck both stores after interrupted switches.

Stop without removing data using `docker compose --env-file .git/ar.env -f sandbox/compose.yaml stop`. Restart with the same Compose command ending in `up -d`. The mock gateway is copied into each site's mu-plugins by install.sh. Rerun the installer after changing mock.php. It returns both sites to PL.

## Day 58 runner contract

From the repository root, run `python3 sandbox/run.py A AR-008-M 5000 --market PL`.
Use B for UCP. The input is one fixture SKU, one unit and a positive integer budget in minor units. Default mode quotes only. Add `--purchase` for one simulated order, which consumes stock. Use `--model qwen3:1.7b` with local Ollama for a model decision at checkout. The default deterministic path establishes a baseline without inference.

Only local guest sessions are allowed. The runner verifies the Docker network, payment configuration and cart quote. UCP must match the WooCommerce quote. Limits default to 16 calls and 90 seconds. Use `--steps` and `--seconds` to lower them. Each run writes a private JSONL file in .git/agentready-runs. Supply the same UUID with `--run-id` to prevent duplicate execution. Keep that file for deduplication. No automatic retries. Reconcile uncertain writes against WooCommerce before starting another run.

Output is one JSON object with run_id and code. Exit 0 means quoted or completed, 2 means invalid input or duplicate ID, 3 means blocked, 4 means a runtime failure, and 5 means checkout needs reconciliation. Only the API outcome is reported. Independent verification is still required.

## Day 59 scenario contract

Use Python 3.10+ and install the YAML reader in a private environment.

```bash
python3 -m venv .git/scenario-env
.git/scenario-env/bin/pip install PyYAML==6.0.5
.git/scenario-env/bin/python -B sandbox/suite.py sandbox/scenarios.yaml --purchase
```

Use a dedicated, idle PL sandbox. The suite never changes markets or resets stock. Run once per fixture baseline. Each invocation gets fresh IDs. The included suite consumes one AR-007-L if successful. Without --purchase a suite containing a purchase is rejected before execution.

Version 1 accepts 1–50 cases with unique IDs. Each case requests one unit of an exact variant. Budget and expected total are integer minor units. Use null for an unavailable item. Expected outcomes are quoted, completed, budget_exceeded or unavailable. Each case runs once without a model. A failed price comparison remains a store failure even if checkout was safely blocked.

Each JSON output line gives the case, run ID, observed code and verdict. Read-only WP-CLI snapshots check the latest order and completed/processing count independently. Exit 0 means all passed, 1 means a failed expectation, 2 means invalid input and 3 means incomplete evidence or an unsafe run. Stop after a discrepancy. Inspect the trace and order before any rerun.

## Day 62 consistency checks

Install Playwright in the scenario environment with `.git/scenario-env/bin/pip install playwright==1.66.0`. Use installed Chrome. Copy the updated local mock.php to wp-content/mu-plugins/agentready.php in both sandbox containers. The local-only visibility filter makes the fixture pages available to guest browsers.

Run `.git/scenario-env/bin/python -B sandbox/consistency.py PL` after selecting the market with market.sh. One fresh guest browser per store compares AR-008-M against the Store API, the visible checkout and B's UCP quote. No payment is submitted. Each JSON row contains observations in minor units and mismatched fields. Exit 0 means parity, 1 means a discrepancy and 2 means missing evidence. The offline --self-test checks intentional discrepancies without changing store data.
