#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
test "$(id -u)" -ne 0
test "$(uname -m)" = x86_64
test "$(uname -s)" = Linux
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-timeout-coupon-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/verify_lifecycle.py" \
    "$server/usr/sbin/mysqld" "$server/usr" "$aio"
