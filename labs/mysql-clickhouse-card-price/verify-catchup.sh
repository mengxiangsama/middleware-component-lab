#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here="$lab/../mysql-commission-settlement"
ch="$lab/../clickhouse-visit-pv-uv"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-ch-card.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
test "$(id -u)" -ne 0
. "$ch/server-env.sh"
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here:$ch" TMPDIR="$tmp" \
    python3 -B "$lab/check_catchup.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$ch22" "$tmp/ch"
