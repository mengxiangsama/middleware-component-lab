#!/bin/sh
set -eu
case "$#" in
    0) mode=--ram-misfire ;;
    1)
        case "$1" in
            --jdbc-crash|--cluster) mode="$1" ;;
            *) exit 2 ;;
        esac
        ;;
    *) exit 2 ;;
esac
test "$(id -u)" -ne 0
unset PYTHONOPTIMIZE
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here="$lab/../mysql-commission-settlement"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/quartz-mysql-close.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM
case "$(uname -s):$(uname -m)" in
    Linux:x86_64)
        . "$here/mysql-env.sh"
        binary=$server/usr/sbin/mysqld
        base=$server/usr
        ;;
    Darwin:arm64) . "$here/mysql-macos-env.sh" ;;
    *) exit 2 ;;
esac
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
    printf '%s  %s\n' "$hash" "$name" | (
        cd "$jars"
        if command -v sha256sum >/dev/null; then sha256sum -c -; else shasum -a 256 -c -; fi
    )
done < "$lab/artifacts.txt"
TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/run.py" "$mode" "$binary" "$base" "$aio" "$jars"
