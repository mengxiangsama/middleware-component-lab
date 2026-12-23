#!/bin/sh
set -eu
python3 -c 'import sys; sys.exit(0 if __debug__ else "Requires assertions enabled")'
case "${1:-}" in
    "") test "$#" -eq 0; entry=verify.py ;;
    --cutover) test "$#" -eq 1; entry=verify_cutover.py ;;
    --cutoff-observation) test "$#" -eq 1; entry=verify_cutoff_observation.py ;;
    --missing-runs) test "$#" -eq 1; entry=verify_missing_runs.py ;;
    *) exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/shift-coverage.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$lab/$entry" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
