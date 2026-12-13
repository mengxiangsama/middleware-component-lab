#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
case "$#:${1:-}" in
    0:) runner=verify.py ;;
    1:--retention) runner=verify_retention.py ;;
    1:--dispatch-recovery) runner=verify_dispatch_recovery.py ;;
    *) echo "usage: $0 [--retention | --dispatch-recovery]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -s)/$(uname -m)" = Linux/x86_64
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-warehouse-quota.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
here="$lab/../mysql-commission-settlement"
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$lab/$runner" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
