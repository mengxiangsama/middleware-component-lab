#!/bin/sh
set -eu
test "$#" -eq 0
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-catalog-approval.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
ranker=$lab/../sklearn-catalog-category-review
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here:$ranker" python3 -B "$lab/verify_approval.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
