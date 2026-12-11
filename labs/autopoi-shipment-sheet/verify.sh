#!/bin/sh
set -eu
test "$#" -eq 0
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/autopoi-shipment-sheet.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
export LAB_JAR_DEST="$tmp/jars"
mkdir "$LAB_JAR_DEST"
xargs -P 5 -n 2 sh -eu -c '
    jar=$LAB_JAR_DEST/${1##*/}.jar
    curl -fLsS --retry 1 --connect-timeout 8 --max-time 25 \
        "https://repo.maven.apache.org/maven2/$1.jar" -o "$jar"
    printf "%s  %s\n" "$0" "$jar" | sha256sum -c -
' < "$lab/artifacts.txt"
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/run_mysql.py" \
    "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$tmp"
