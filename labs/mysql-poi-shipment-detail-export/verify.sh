#!/bin/sh
set -eu
test "$#" -eq 0
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/shipment-detail.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
command -v java >/dev/null
. "$here/mysql-env.sh"

jars=${LAB_EXPORT_JARS:-"$tmp/jars"}
mkdir -p "$tmp/jars"
if test -z "${LAB_EXPORT_JARS:-}"; then
    cut -d ' ' -f 2 "$lab/artifacts.txt" | xargs -r -P 6 -I '{}' sh -eu -c '
        gav=$1
        curl -fLsS --retry 1 --connect-timeout 8 --max-time 45 \
            "https://repo.maven.apache.org/maven2/$gav.jar" -o "$2/${gav##*/}.jar"
    ' sh '{}' "$jars"
fi
cp=
while read -r hash gav; do
    file=$jars/${gav##*/}.jar
    printf '%s  %s\n' "$hash" "$file" | sha256sum -c -
    cp=${cp:+"${cp}:"}$file
done < "$lab/artifacts.txt"
LAB_EXPORT_CP="$cp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$lab/verify.py" \
    "$server/usr/sbin/mysqld" "$server/usr" "$aio"
