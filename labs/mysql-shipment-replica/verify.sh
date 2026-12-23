#!/bin/sh
set -eu
test "$(id -u)" -ne 0
test "$(uname -sm)" = 'Linux x86_64'
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-shipment-replica.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/run.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$tmp"
