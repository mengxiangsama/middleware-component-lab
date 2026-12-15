#!/bin/sh
set -eu
test "$#" -eq 0
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-sku-copy-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
command -v node >/dev/null
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/verify_copy.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
