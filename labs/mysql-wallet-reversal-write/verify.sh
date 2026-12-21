#!/bin/sh
set -eu
test "$#" -le 1
case "${1:-}" in
    "") runner=verify_write.py ;;
    --shared-balance) runner=verify_shared_balance.py ;;
    --spend) runner=verify_spend.py ;;
    --receipt) runner=verify_receipt.py ;;
    --partial) runner=verify_partial.py ;;
    *) echo "usage: verify.sh [--shared-balance|--spend|--receipt|--partial]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-wallet-reversal-write-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$runner" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
