#!/bin/sh
set -eu
case "${1:-}" in
    '') test "$#" -eq 0; script=verify_page.py ;;
    --value) test "$#" -eq 1; script=verify_value.py ;;
    --export-scope) test "$#" -eq 1; script=verify_export.py ;;
    --snapshot) test "$#" -eq 1; script=verify_snapshot.py ;;
    *) echo "usage: $0 [--value | --export-scope | --snapshot]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-shipment-page-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$script" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
