#!/bin/sh
set -eu
case "${1-}" in
  "") entry=verify_spu.py ;;
  --cancel) entry=verify_cancel.py ;;
  *) exit 2 ;;
esac
test "$#" -le 1
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-spu-limit-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$entry" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
