#!/bin/sh
set -eu
test "$#" -le 1
case "${1:-}" in
  "") example=verify_ltv.py ;;
  --dashboard) example=verify_dashboard.py ;;
  --net) example=verify_net.py ;;
  --cumulative-net) example=verify_cumulative_net.py ;;
  *) echo "usage: verify.sh [--dashboard|--net|--cumulative-net]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-cohort-ltv-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$example" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
