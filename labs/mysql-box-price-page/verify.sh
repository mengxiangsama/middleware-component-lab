#!/bin/sh
set -eu
lab=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH='' cd -- "$lab/../mysql-commission-settlement" && pwd)
case "${1:-}" in
    ""|--versioned-jdbc) test "$#" -le 1 ;;
    *) echo "usage: sh verify.sh [--versioned-jdbc]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -m)" = x86_64
test "$(uname -s)" = Linux
tmp=$(mktemp -d "${TMPDIR:-/tmp}/box-price-page.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
if test "${1:-}" = --versioned-jdbc; then
    name=mysql-connector-j-8.4.0.jar
    jar=$tmp/$name
    curl -fLsS --connect-timeout 8 --max-time 30 \
        "https://repo.maven.apache.org/maven2/com/mysql/mysql-connector-j/8.4.0/$name" -o "$jar"
    printf '%s  %s\n' d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5 "$jar" | sha256sum -c -
    PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$lab/verify_versioned.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$jar"
else
    PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$lab/verify.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
fi
