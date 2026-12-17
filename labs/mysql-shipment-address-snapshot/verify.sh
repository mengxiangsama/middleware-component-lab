#!/bin/sh
set -eu
python3 -c 'import sys; sys.exit(0 if __debug__ else "Requires assertions enabled")'
case "$#:${1:-}" in
    0:) target=check.py ;;
    1:--sweep) target=verify_sweep.py ;;
    1:--wakeup) target=verify_wakeup.py ;;
    *) exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/shipment-address.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
paths="$driver:$here"
set --
if [ "$target" = verify_wakeup.py ]; then
    nats_lab="$lab/../nats-mysql-order-timeout"
    . "$nats_lab/nats-env.sh"
    paths="$paths:$nats_driver:$nats_lab"
    set -- "$nats_server"
fi
PYTHONNOUSERSITE=1 PYTHONPATH="$paths" python3 -B "$lab/$target" \
    "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$@"
