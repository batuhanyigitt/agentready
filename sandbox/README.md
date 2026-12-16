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
