#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
fetch() {
  local target=".git/$1" candidate=".git/$1"
  if [ ! -s "$target" ]; then
    candidate="$target.part"
    curl -fsSL --proto '=https' "$2" -o "$candidate"
  fi
  if ! printf '%s  %s\n' "$3" "$candidate" | shasum -a 256 -c -; then
    echo "Integrity check failed for $1" >&2
    exit 1
  fi
  if [ "$candidate" != "$target" ]; then
    mv "$candidate" "$target"
  fi
}
fetch wp.phar https://raw.githubusercontent.com/wp-cli/builds/1ff5bf0db73ac8ea6a1ea1b4db88ed76ab6f7a28/phar/wp-cli.phar 9fa301a5a49818abc77f5a0c70656978487cefc53150c1abc3ac2562d733a161
fetch wc.zip https://downloads.wordpress.org/plugin/woocommerce.11.3.2.zip fc14c4f29b37ce23074bddd243784dcffdd4f991cfe87c24c2a5ff3278881455
fetch m.zip https://github.com/WordPress/mcp-adapter/releases/download/v0.7.3/mcp-adapter.zip 425fe58a58a4ab938d8135556c8baf272f11cd2622b49b3ddfed43cdebff942d
fetch ucp.zip https://downloads.wordpress.org/plugin/ucp-acp-agent-for-woocommerce.0.1.0.zip 168a5ab9636b4802c70e0805d1f7bf08a81115a4215205f24a38112cc18e4a4e
if [ "${1:-}" = --verify-only ]; then exit 0; fi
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
