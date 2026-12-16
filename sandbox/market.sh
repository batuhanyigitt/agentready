#!/bin/bash
set -eu
case "${1:-}" in PL|DE|TR) ;; *) exit 2 ;; esac
for site in a b; do
  docker exec -u www-data "agentready-$site-1" php -d memory_limit=512M /tmp/wp.phar eval-file /tmp/fixtures.php "$1"
done
