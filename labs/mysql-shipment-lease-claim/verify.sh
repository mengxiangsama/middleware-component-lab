#!/bin/sh
set -eu
case "$#" in
  0) mode=--complete ;;
  1) test "$1" = --renew; mode="$1" ;;
  *) exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -s)/$(uname -m)" = Linux/x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-shipment-lease.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$lab/verify.py" "$mode" \
    "$server/usr/sbin/mysqld" "$server/usr" "$aio"
