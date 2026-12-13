#!/bin/sh
set -eu
test "$#" -le 1
mode=${1:-}
case "$mode" in ""|--pool|--after-commit) ;; *) echo 'Usage: verify.sh [--pool | --after-commit]' >&2; exit 2 ;; esac
test "$(id -u)" -ne 0
test "$(uname -s)/$(uname -m)" = Linux/x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/spring-box-tx.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
jars="$tmp/jars"
mkdir "$jars"
cat "$lab/artifacts.txt" > "$tmp/jar-list"
if [ "$mode" = --pool ]; then cat "$lab/pool-artifacts.txt" >> "$tmp/jar-list"; fi
while read -r checksum gav; do
    file=${gav##*/}.jar
    # A supplied prefetch directory is read-only; copy exactly pinned files.
    if test -n "${LAB_SPRING_JARS:-}"; then
        cp "$LAB_SPRING_JARS/$file" "$jars/$file"
    else
        curl -fLsS --retry 1 --connect-timeout 8 --max-time 30 \
            "https://repo.maven.apache.org/maven2/$gav.jar" -o "$jars/$file"
    fi
    printf '%s  %s\n' "$checksum" "$file" | (cd "$jars" && sha256sum -c -)
done < "$tmp/jar-list"
TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/run_mysql.py" \
    "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$tmp" "$jars" "$mode"
