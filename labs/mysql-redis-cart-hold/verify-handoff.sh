#!/bin/sh
set -eu
test "$#" -eq 0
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
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/verify_handoff.py" \
    "$server/usr/sbin/mysqld" "$server/usr" "$aio"
