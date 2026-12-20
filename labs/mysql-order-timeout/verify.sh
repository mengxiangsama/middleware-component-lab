#!/bin/sh
set -eu
case "$#:${1:-}" in
  0:) target=run_lab.py ;;
  1:--bounded-scan) target=bounded_scan.py ;;
  1:--backoff) target=retry_scan.py ;;
  1:--parallel) target=parallel_close.py ;;
  1:--parallel-retry) target=parallel_retry.py ;;
  *) echo "usage: sh verify.sh [--bounded-scan|--backoff|--parallel|--parallel-retry]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -m)" = x86_64
test "$(uname -s)" = Linux
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-timeout-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$target" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
