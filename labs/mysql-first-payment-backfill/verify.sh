#!/bin/sh
set -eu
case "${1:-}" in
    "") checker=verify_report.py ;;
    --impact) checker=verify_impact.py ;;
    --publish) checker=verify_publish.py ;;
    --void) checker=verify_void.py ;;
    *) echo "Usage: $0 [--impact|--publish|--void]" >&2; exit 2 ;;
esac
test "$#" -le 1
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-first-payment-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$checker" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
