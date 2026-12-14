#!/bin/sh
set -eu
case "$#" in
    0) check=outbox.py ;;
    1) case "$1" in --late-commit) check=verify_late_commit.py ;; --status-snapshot) check=verify_status.py ;; --ordered-delta) check=verify_delta.py ;; *) exit 2 ;; esac ;;
    *) exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -m)" = x86_64
test "$(uname -s)" = Linux
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/nats-mysql-outbox-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
mysql_lab=$(CDPATH= cd -- "$lab/../mysql-order-timeout" && pwd)
nats_lab=$(CDPATH= cd -- "$lab/../nats-mysql-order-timeout" && pwd)
. "$nats_lab/nats-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$nats_driver:$here:$mysql_lab:$nats_lab" python3 -B \
    "$lab/$check" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$nats_server"
