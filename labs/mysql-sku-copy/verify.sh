#!/bin/sh
set -eu
case "$#:${1:-}" in
    0:) checker=verify_copy.py ;;
    1:--preview) checker=verify_preview.py ;;
    *) echo "Usage: $0 [--preview]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
command -v node >/dev/null
python3 -c 'import sys; sys.exit(0 if __debug__ and sys.version_info >= (3, 8) else "Requires Python 3.8+ with assertions enabled")'
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-sku-copy-pkg.XXXXXXXX")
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
    *) echo "Requires Linux x86_64 or macOS arm64" >&2; exit 2 ;;
esac
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$checker" "$binary" "$base" "$aio"
