#!/bin/sh
set -eu
case "$#" in
    0) check=outbox.py ;;
    1) case "$1" in --retry-schedule) check=verify_retry_schedule.py ;; --late-commit) check=verify_late_commit.py ;; --status-snapshot) check=verify_status.py ;; --ordered-delta) check=verify_delta.py ;; --retire) check=verify_retire.py ;; --retire-all) check=verify_retire_all.py ;; --retire-split) check=verify_retire_split.py ;; *) exit 2 ;; esac ;;
    *) exit 2 ;;
esac
test "$(id -u)" -ne 0
python3 -c 'import sys; sys.exit(0 if __debug__ else "Requires Python assertions enabled")'
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/nats-mysql-outbox-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
case "$(uname -s):$(uname -m)" in
    Linux:x86_64)
        . "$here/mysql-env.sh"
        binary=$server/usr/sbin/mysqld
        base=$server/usr
        ;;
    Darwin:arm64) . "$here/mysql-macos-env.sh" ;;
    *) echo "Requires Linux x86_64 or macOS arm64" >&2; exit 2 ;;
esac
mysql_lab=$(CDPATH= cd -- "$lab/../mysql-order-timeout" && pwd)
nats_lab=$(CDPATH= cd -- "$lab/../nats-mysql-order-timeout" && pwd)
. "$nats_lab/nats-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$nats_driver:$here:$mysql_lab:$nats_lab" python3 -B \
    "$lab/$check" "$binary" "$base" "$aio" "$nats_server"
