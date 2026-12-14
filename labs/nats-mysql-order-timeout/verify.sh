#!/bin/sh
set -eu
case "$#:${1:-}" in
    0:) checker=integration.py ;;
    1:--max-deliver) checker=verify_max_deliver.py ;;
    *) echo "Usage: $0 [--max-deliver]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -m)" = x86_64
test "$(uname -s)" = Linux
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/nats-mysql-timeout-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
mysql_lab=$(CDPATH= cd -- "$lab/../mysql-order-timeout" && pwd)
. "$lab/nats-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$nats_driver:$here:$mysql_lab" python3 -B \
    "$lab/$checker" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$nats_server"
