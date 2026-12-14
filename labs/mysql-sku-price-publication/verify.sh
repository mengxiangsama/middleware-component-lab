#!/bin/sh
set -eu
case "$#" in
    0) check=verify_price.py ;;
    1) case "$1" in
           --page) check=verify_page.py ;;
           --dto) check=verify_dto.py ;;
           *) exit 2 ;;
       esac ;;
    *) exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-sku-price-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
if test "$check" = verify_dto.py; then
    command -v java >/dev/null
    command -v keytool >/dev/null
    jars="$tmp/jars"
    mkdir "$jars"
    while read -r hash gav; do
        dest="$jars/${gav##*/}.jar"
        if test -n "${LAB_PRICE_JARS:-}"; then
            cp "$LAB_PRICE_JARS/${gav##*/}.jar" "$dest"
        else
            curl -fLsS --retry 1 --connect-timeout 8 --max-time 30                 "https://repo.maven.apache.org/maven2/$gav.jar" -o "$dest"
        fi
        printf '%s  %s\n' "$hash" "$dest" | sha256sum -c -
    done < "$lab/../mysql-jackson-box-drilldown/artifacts.txt"
    set -- "$jars"
else
    set --
fi
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$check" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$@"
