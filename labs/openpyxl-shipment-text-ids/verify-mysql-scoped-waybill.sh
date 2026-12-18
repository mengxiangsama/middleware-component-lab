#!/bin/sh
set -eu
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
python3 -c 'import sys; sys.exit(0 if __debug__ else "Requires assertions enabled")'
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here="$lab/../mysql-commission-settlement"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-scoped-waybill.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM
. "$here/mysql-env.sh"
sheet=${LAB_OPENPYXL_DIR:-"$tmp/sheet"}
if [ -z "${LAB_OPENPYXL_DIR:-}" ]; then
    python3 -m pip --disable-pip-version-check install --no-cache-dir --only-binary=:all: \
        --retries 1 --timeout 12 --target "$sheet" -r "$lab/requirements.txt"
fi
PYTHONNOUSERSITE=1 PYTHONPATH="$sheet:$driver:$here" python3 -B "$lab/verify_mysql_scoped_waybill.py" \
    "$server/usr/sbin/mysqld" "$server/usr" "$aio"
