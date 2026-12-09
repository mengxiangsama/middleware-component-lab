#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
test "$#" -eq 0
test "$(id -u)" -ne 0
test "$(uname -s)/$(uname -m)" = Linux/x86_64
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-warehouse-quota.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
here="$lab/../mysql-commission-settlement"
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$lab/verify.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
