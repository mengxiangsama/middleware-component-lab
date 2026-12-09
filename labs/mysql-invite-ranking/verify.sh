#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here="$lab/../mysql-commission-settlement"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-invite-rank.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
test "$(id -u)" -ne 0
test "$(uname -m)/$(uname -s)" = "x86_64/Linux"
. "$here/mysql-env.sh"
TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/ranking.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
