#!/bin/sh
set -eu
mode=
case "${1:-}" in
    "") test "$#" -eq 0; entry=verify_handoff.py ;;
    --bridge) test "$#" -eq 1; entry=verify_bridge.py ;;
    --bridge-http) test "$#" -eq 1; entry=verify_bridge.py; mode=--http ;;
    --multi) test "$#" -eq 1; entry=verify_multi_handoff.py ;;
    *) exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
unset PYTHONOPTIMIZE
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/cart-handoff.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$entry" \
    "$server/usr/sbin/mysqld" "$server/usr" "$aio" ${mode:+"$mode"}
