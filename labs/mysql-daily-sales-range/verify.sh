#!/bin/sh
set -eu
case ${1:-} in
    "") test "$#" -eq 0; script=verify_daily.py ;;
    --movement) test "$#" -eq 1; script=verify_movement.py ;;
    *) echo "usage: sh verify.sh [--movement]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-daily-sales-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$script" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
