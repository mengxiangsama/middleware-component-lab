#!/bin/sh
set -eu
mode=
case "${1:-}" in
    "") test "$#" -eq 0; entry=verify_handoff.py ;;
    --bridge) test "$#" -eq 1; entry=verify_bridge.py ;;
    --bridge-http) test "$#" -eq 1; entry=verify_bridge.py; mode=--http ;;
    --bridge-mtls) test "$#" -eq 1; entry=verify_bridge.py; mode=--mtls ;;
    --bridge-recovery) test "$#" -eq 1; entry=verify_bridge.py; mode=--recovery ;;
    --multi) test "$#" -eq 1; entry=verify_multi_handoff.py ;;
    *) exit 2 ;;
esac
test "$(id -u)" -ne 0
unset PYTHONOPTIMIZE
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/cart-handoff.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
case "$(uname -s):$(uname -m)" in
    Linux:x86_64)
        . "$here/mysql-env.sh"
        binary=$server/usr/sbin/mysqld
        base=$server/usr
        ;;
    Darwin:arm64) . "$here/mysql-macos-env.sh" ;;
    *) exit 2 ;;
esac
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$entry" \
    "$binary" "$base" "$aio" ${mode:+"$mode"}
