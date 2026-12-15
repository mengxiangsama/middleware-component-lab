#!/bin/sh
set -eu
test "$#" -eq 0
test "$(id -u)" -ne 0
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/visit-upstream.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
. "$lab/server-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$lab/verify_upstream.py" \
    "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$ch22" "$tmp/instance"
