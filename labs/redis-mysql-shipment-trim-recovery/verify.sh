#!/bin/sh
set -eu
case "${1:-}" in
    "") checker=verify_trim.py ;;
    --restart) checker=verify_restart.py ;;
    --claim-cursor) checker=verify_cursor.py ;;
    --rdb) checker=verify_rdb.py ;;
    --aof) checker=verify_aof.py ;;
    --retry-due) checker=verify_retry_due.py ;;
    *) echo "Usage: $0 [--restart | --claim-cursor | --rdb | --aof | --retry-due]" >&2; exit 2 ;;
esac
test "$#" -le 1
test "$(id -u)" -ne 0
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$lab/isolated-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$checker" \
    "$binary" "$base" "$aio" "$redis" "$cli" "$tmp"
