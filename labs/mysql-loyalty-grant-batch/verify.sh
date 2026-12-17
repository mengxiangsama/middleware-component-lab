#!/bin/sh
set -eu
test "$#" -le 1
case "${1:-}" in
  "") example=verify_grant.py ;;
  --revision) example=verify_revision.py ;;
  *) echo "usage: verify.sh [--revision]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-loyalty-grant-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$example" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
