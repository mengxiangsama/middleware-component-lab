#!/bin/sh
set -eu
case "${1:-}" in
    '') test "$#" -eq 0; script=verify_return.py ;;
    --first-visit) test "$#" -eq 1; script=verify_first.py ;;
    --snapshot|--paired) test "$#" -eq 1; script=verify_paired.py ;;
    *) echo "usage: $0 [--first-visit|--snapshot|--paired]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-dormant-return-pkg.XXXXXXXX")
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
unset PYTHONOPTIMIZE
deps=$driver:$here
mode=${1:-}
set -- "$binary" "$base" "$aio"
if test "$mode" = --snapshot; then
    set -- "$@" --snapshot
elif test "$mode" = --paired; then
    duck=${LAB_DUCKDB_DIR:-$tmp/duck}
    if test -z "${LAB_DUCKDB_DIR:-}"; then
        python3 -m pip --disable-pip-version-check install --only-binary=:all: --no-cache-dir --no-deps --no-compile \
            --retries 2 --timeout 25 --target "$duck" duckdb==1.4.4
    fi
    deps=$deps:$duck
fi
TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$deps" python3 -B "$lab/$script" "$@"
