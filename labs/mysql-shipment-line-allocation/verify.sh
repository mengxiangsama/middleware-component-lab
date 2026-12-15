#!/bin/sh
set -eu
case "$#:${1:-}" in
    0:) target=check.py ;;
    1:--waybill) target=verify_waybill.py ;;
    1:--order-fulfillment) target=verify_fulfillment.py ;;
    *) exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/shipment-lines.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$target" \
    "$server/usr/sbin/mysqld" "$server/usr" "$aio"
