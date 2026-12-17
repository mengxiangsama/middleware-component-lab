#!/bin/sh
set -eu
unset PYTHONOPTIMIZE
case "$#:${1:-}" in
    0:) snapshot=0 ;;
    1:--snapshot) snapshot=1 ;;
    *) echo "usage: sh verify.sh [--snapshot]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/shipment-detail.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
command -v java >/dev/null
command -v javac >/dev/null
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
mkdir -p "$tmp/jars"
if test -z "${LAB_EXPORT_JARS:-}"; then
    cut -d ' ' -f 2 "$lab/artifacts.txt" | xargs -P 6 -I '{}' sh -eu -c '
        gav=$1
        curl -qfLsS --retry 1 --connect-timeout 8 --max-time 45 \
            "https://repo.maven.apache.org/maven2/$gav.jar" -o "$2/${gav##*/}.jar"
    ' sh '{}' "$jars"
fi
cp=
while read -r hash gav; do
    file=$jars/${gav##*/}.jar
    if test -n "${LAB_EXPORT_JARS:-}"; then cp "$LAB_EXPORT_JARS/${gav##*/}.jar" "$file"; fi
    printf '%s  %s\n' "$hash" "${file##*/}" | (
        cd "$jars"
        if command -v sha256sum >/dev/null; then sha256sum -c -; else shasum -a 256 -c -; fi
    )
    cp=${cp:+"${cp}:"}$file
done < "$lab/artifacts.txt"
LAB_SNAPSHOT="$snapshot" LAB_EXPORT_CP="$cp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$lab/verify.py" \
    "$binary" "$base" "$aio"
