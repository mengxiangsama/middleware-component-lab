#!/bin/sh
set -eu
python3 -c 'import sys; sys.exit(0 if __debug__ else "Requires assertions enabled")'
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
case ${1:-} in
    ""|--jdbc|--tracking-jdbc|--page|--refund-adjustment|--refund-release|--review-close|--queue-release) test "$#" -le 1 ;;
    *) echo "usage: sh verify.sh [--jdbc|--tracking-jdbc|--page|--refund-adjustment|--refund-release|--review-close|--queue-release]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -m)" = x86_64
test "$(uname -s)" = Linux
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-commission-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

. "$here/mysql-env.sh"
if test "${1:-}" = --jdbc || test "${1:-}" = --tracking-jdbc; then
    name=mysql-connector-j-8.4.0.jar
    if test -n "${LAB_CONNECTOR_J_JAR:-}"; then
        jar=$LAB_CONNECTOR_J_JAR
    else
        jar=$tmp/$name
        curl -fLsS --connect-timeout 8 --max-time 30 \
            "https://repo.maven.apache.org/maven2/com/mysql/mysql-connector-j/8.4.0/$name" -o "$jar"
    fi
    printf '%s  %s\n' d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5 "$jar" | sha256sum -c -
    mode=commission
    if test "$1" = --tracking-jdbc; then mode=tracking; fi
    PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$here/verify_jdbc.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$jar" "$mode"
elif test "${1:-}" = --page; then
    PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$here/verify_pagination.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
elif test "${1:-}" = --refund-release; then
    PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$here/refund_release.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
elif test "${1:-}" = --review-close; then
    PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$here/review_close.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
elif test "${1:-}" = --queue-release; then
    PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$here/verify_queue_release.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
elif test "${1:-}" = --refund-adjustment; then
    PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$here/refund_adjustment.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
else
    PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$here/verify.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
fi
