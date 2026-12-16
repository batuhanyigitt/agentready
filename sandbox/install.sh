#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
fetch() {
  if [ ! -s ".git/$1" ]; then
    curl -fsSL "$2" -o ".git/$1.part"
    mv ".git/$1.part" ".git/$1"
  fi
}
fetch wp.phar https://raw.githubusercontent.com/wp-cli/builds/gh-pages/phar/wp-cli.phar
fetch wc.zip https://downloads.wordpress.org/plugin/woocommerce.11.3.2.zip
fetch m.zip https://github.com/WordPress/mcp-adapter/releases/download/v0.7.3/mcp-adapter.zip
fetch ucp.zip https://downloads.wordpress.org/plugin/ucp-acp-agent-for-woocommerce.0.1.0.zip
for site in a b; do
  container=agentready-$site-1
  port=8156
  if [ "$site" = b ]; then port=8256; fi
  docker cp .git/wp.phar "$container:/tmp/wp.phar"
  wp_local() { docker exec -i -u www-data "$container" php /tmp/wp.phar "$@"; }
  if ! wp_local core is-installed; then
    openssl rand -hex 32 | wp_local core install --url="http://127.0.0.1:$port" --title="AgentReady $site" --admin_user=fixture_admin --admin_email=admin@example.invalid --skip-email --prompt=admin_password >/dev/null 2>&1
  fi
  wp_local rewrite structure '/%postname%/'
  for archive in wc m ucp; do
    if [ "$archive" = ucp ] && [ "$site" = a ]; then continue; fi
    case "$archive" in
      wc) plugin=woocommerce ;;
      m) plugin=mcp-adapter ;;
      ucp) plugin=ucp-acp-agent-for-woocommerce ;;
    esac
    if wp_local plugin is-active "$plugin"; then continue; fi
    docker cp ".git/$archive.zip" "$container:/tmp/$archive.zip"
    wp_local plugin install "/tmp/$archive.zip" --activate
    wp_local plugin is-active "$plugin"
  done
  docker exec "$container" mkdir -p wp-content/mu-plugins
  docker cp sandbox/mock.php "$container:/var/www/html/wp-content/mu-plugins/agentready.php"
  wp_local plugin list --status=active --skip-update-check
  wp_local theme list --status=active --skip-update-check
done
bash sandbox/market.sh PL
