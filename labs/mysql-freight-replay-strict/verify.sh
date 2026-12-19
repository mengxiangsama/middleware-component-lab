#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here="$lab/../mysql-commission-settlement"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM
export TMPDIR="$tmp" PYTHONNOUSERSITE=1
. "$here/mysql-env.sh"
PYTHONPATH="$driver:$here" python3 -B "$lab/check.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
