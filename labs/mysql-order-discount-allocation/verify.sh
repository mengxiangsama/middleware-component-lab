#!/bin/sh
set -eu
if test "$#" -gt 1 || { test "$#" -eq 1 && test "$1" != --audit && test "$1" != --go; }; then
    echo "usage: sh verify.sh [--audit|--go]" >&2
    exit 2
fi
python3 -B -c 'import sys; sys.exit(0 if __debug__ else "enable Python assertions")'
test "$(id -u)" -ne 0
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-discount-line.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
case "$(uname -s):$(uname -m)" in
    Darwin:arm64) . "$here/mysql-macos-env.sh" ;;
    Linux:x86_64)
        . "$here/mysql-env.sh"
        binary=$server/usr/sbin/mysqld
        base=$server/usr ;;
    *) echo "requires macOS arm64 or Linux x86_64" >&2; exit 1 ;;
esac
export PYTHONNOUSERSITE=1
export PYTHONPATH="$driver:$here"
script=verify_allocation.py
if test "${1:-}" = --go; then
    go -C "$lab/../go-decimal-invoice-discount" build -mod=readonly -o "$tmp/verifyshares" ./cmd/verifyshares
    export LAB_SHARE_CHECK="$tmp/verifyshares"
    script=verify_go.py
elif test "$#" -eq 1; then
    pan=$lab/../pandas-effective-price-at-order
    deps=${LAB_PANDAS_DIR:-$tmp/audit}
    if test -z "${LAB_PANDAS_DIR:-}"; then
        python3 -m pip --disable-pip-version-check install --no-cache-dir --only-binary=:all: \
            --retries 1 --timeout 15 --target "$deps" -r "$pan/requirements.txt"
    fi
    export PYTHONPATH="$driver:$here:$pan:$deps"
    script=verify_discount_audit.py
fi
python3 -B "$lab/$script" "$binary" "$base" "$aio"
