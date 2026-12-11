#!/bin/sh
set -eu
test "$#" -eq 0
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/box-drilldown.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
command -v node >/dev/null
command -v java >/dev/null
jars=${LAB_DRILLDOWN_JARS:-"$tmp/jars"}
mkdir -p "$tmp/jars"
central=https://repo.maven.apache.org/maven2
while read -r hash gav; do
    file=$jars/${gav##*/}.jar
    if test -z "${LAB_DRILLDOWN_JARS:-}"; then
        curl -fLsS --retry 1 --connect-timeout 8 --max-time 30 "$central/$gav.jar" -o "$file"
    fi
    printf '%s  %s\n' "$hash" "$file" | sha256sum -c -
done < "$lab/artifacts.txt"
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/run_lab.py" \
    "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$jars"
