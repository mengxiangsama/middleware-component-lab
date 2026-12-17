#!/bin/sh
set -eu
case "$#" in
    0) mode=--ram-misfire ;;
    1) case "$1" in --jdbc-crash|--nacos) mode="$1" ;; *) exit 2 ;; esac ;;
    *) exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here="$lab/../mysql-commission-settlement"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-promotion-authority.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM
. "$here/mysql-env.sh"
jar="$tmp/mysql-connector-j.jar"
if test -n "${LAB_CONNECTOR_JAR:-}"; then
    cp "$LAB_CONNECTOR_JAR" "$jar"
else
    curl -fLsS --connect-timeout 12 --max-time 45 --retry 1 \
        https://repo.maven.apache.org/maven2/com/mysql/mysql-connector-j/8.4.0/mysql-connector-j-8.4.0.jar -o "$jar"
fi
printf '%s  %s\n' d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5 "$jar" | sha256sum -c -
LAB_PROMOTION_MODE="$mode" TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/run.py" \
    "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$jar"
