#!/bin/sh
set -eu
case "$#" in
    0) mode=--ram-misfire ;;
    1) test "$1" = --jdbc-crash; mode="$1" ;;
    *) exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here="$lab/../mysql-commission-settlement"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/quartz-mysql-close.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM
. "$here/mysql-env.sh"
jars="$tmp/jars"
mkdir "$jars"
while read -r hash gav; do
    name=${gav##*/}.jar
    if test -n "${LAB_QUARTZ_JARS:-}"; then
        cp "$LAB_QUARTZ_JARS/$name" "$jars/$name"
    else
        curl -fLsS --connect-timeout 12 --max-time 35 --retry 1 "https://repo.maven.apache.org/maven2/$gav.jar" -o "$jars/$name" ||
            curl -fLsS --connect-timeout 12 --max-time 35 "https://repo1.maven.org/maven2/$gav.jar" -o "$jars/$name"
    fi
    printf '%s  %s\n' "$hash" "$name" | (cd "$jars" && sha256sum -c -)
done < "$lab/artifacts.txt"
TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/run.py" "$mode" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$jars"
