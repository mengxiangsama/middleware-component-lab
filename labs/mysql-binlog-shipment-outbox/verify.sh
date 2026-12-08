#!/bin/sh
set -eu
test "$#" -eq 0
test "$(id -u)" -ne 0
test "$(uname -m)" = x86_64
test "$(uname -s)" = Linux
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-binlog-outbox.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
if [ -n "${LAB_CDC_DRIVER_DIR:-}" ]; then
    cdc=$LAB_CDC_DRIVER_DIR
else
    cdc=$tmp/cdc
    python3 -m pip --disable-pip-version-check install --no-cache-dir --only-binary=:all: \
        --retries 1 --timeout 15 --target "$cdc" 'mysql-replication==1.0.17' 'PyMySQL==1.1.2' 'packaging==26.4'
fi
PYTHONNOUSERSITE=1 PYTHONPATH="$cdc:$driver:$here" python3 -B "$lab/run_lab.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
