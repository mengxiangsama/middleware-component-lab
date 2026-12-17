#!/bin/sh
set -eu
test "$#" -eq 0
test "$(id -u)" -ne 0
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-catalog-approval.XXXXXXXX")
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
ranker=$lab/../sklearn-catalog-category-review
TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here:$ranker" python3 -B "$lab/verify_approval.py" "$binary" "$base" "$aio"
