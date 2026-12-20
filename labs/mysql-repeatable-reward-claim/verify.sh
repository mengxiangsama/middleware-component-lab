#!/bin/sh
set -eu
python3 -c 'import sys; sys.exit(0 if __debug__ else "Requires assertions enabled")'
case "${1:-}" in
    "") checker=verify_claim.py ;;
    --external) checker=verify_external.py ;;
    --external-void) checker=verify_external_void.py ;;
    --before-send) checker=verify_before_send.py ;;
    --void) checker=verify_void.py ;;
    *) echo "Usage: $0 [--void|--external|--external-void|--before-send]" >&2; exit 2 ;;
esac
test "$#" -le 1
test "$(id -u)" -ne 0
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-reward-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
case "$(uname -s):$(uname -m)" in
    Linux:x86_64)
        . "$here/mysql-env.sh"
        binary=$server/usr/sbin/mysqld
        base=$server/usr
        ;;
    Darwin:arm64)
        . "$here/mysql-macos-env.sh"
        ;;
    *) echo "Requires Linux x86_64 or macOS arm64" >&2; exit 2 ;;
esac
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$checker" "$binary" "$base" "$aio"
