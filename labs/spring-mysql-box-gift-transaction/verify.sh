#!/bin/sh
set -eu
unset PYTHONOPTIMIZE
test "$#" -le 1
mode=${1:-}
case "$mode" in ""|--pool|--after-commit|--recover-audit) ;; *) echo 'Usage: verify.sh [--pool | --after-commit | --recover-audit]' >&2; exit 2 ;; esac
test "$(id -u)" -ne 0
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/spring-box-tx.XXXXXXXX")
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
    *) exit 2 ;;
esac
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
    printf '%s  %s\n' "$checksum" "$file" | (
        cd "$jars"
        if command -v sha256sum >/dev/null; then sha256sum -c -; else shasum -a 256 -c -; fi
    )
done < "$tmp/jar-list"
TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B -u "$lab/run_mysql.py" \
    "$binary" "$base" "$aio" "$tmp" "$jars" "$mode"
