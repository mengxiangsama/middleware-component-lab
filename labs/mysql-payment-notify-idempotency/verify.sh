#!/bin/sh
set -eu
case "${1:-}" in
    '') test "$#" -eq 0; mode=verify.py ;;
    --signed) test "$#" -eq 1; mode=signed_bridge.py ;;
    --opaque-keys) test "$#" -eq 1; mode=verify_opaque_keys.py ;;
    *) echo "usage: $0 [--signed | --opaque-keys]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -s)/$(uname -m)" = Linux/x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-capture-inbox.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
set --
if test "$mode" = signed_bridge.py; then
    mkdir "$tmp/jars"
    while read -r hash gav; do
        name=${gav##*/}.jar
        curl -fLsS --connect-timeout 8 --max-time 25 "https://repo.maven.apache.org/maven2/$gav.jar" -o "$tmp/jars/$name" ||
            curl -fLsS --connect-timeout 8 --max-time 25 "https://repo1.maven.org/maven2/$gav.jar" -o "$tmp/jars/$name"
        printf '%s  %s\n' "$hash" "$name" | (cd "$tmp/jars" && sha256sum -c -)
    done < "$lab/../alipay-easysdk-app-timeout/artifacts.txt"
    set -- "$tmp/jars"
fi
TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$lab/$mode" \
    "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$@"
