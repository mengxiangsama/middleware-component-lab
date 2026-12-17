#!/bin/sh
set -eu
unset PYTHONOPTIMIZE
case "$#" in
    0) check=verify_price.py ;;
    1) case "$1" in
           --page) check=verify_page.py ;;
           --staged-release) check=verify_staged_release.py ;;
           --dto|--cache) check=verify_dto.py ;;
           *) exit 2 ;;
       esac ;;
    *) exit 2 ;;
esac
test "$(id -u)" -ne 0
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-sku-price-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
case "$(uname -s):$(uname -m)" in
    Linux:x86_64)
        . "$here/mysql-env.sh"
        binary=$server/usr/sbin/mysqld
        base=$server/usr
        checksum() { sha256sum -c -; }
        ;;
    Darwin:arm64)
        . "$here/mysql-macos-env.sh"
        checksum() { shasum -a 256 -c -; }
        ;;
    *) exit 2 ;;
esac

fetch_jar() {
    dest="$jars/${2##*/}.jar"
    if test -n "${LAB_PRICE_JARS:-}"; then
        cp "$LAB_PRICE_JARS/${2##*/}.jar" "$dest"
    else
        curl -qfsSL --proto '=https' --retry 1 --connect-timeout 8 --max-time 30 \
            "https://repo.maven.apache.org/maven2/$2.jar" -o "$dest"
    fi
    printf '%s  %s\n' "$1" "$dest" | checksum
}

if test "$check" = verify_dto.py; then
    command -v java >/dev/null
    command -v keytool >/dev/null
    jars="$tmp/jars"
    mkdir "$jars"
    while read -r hash gav; do
        fetch_jar "$hash" "$gav"
    done < "$lab/../mysql-jackson-box-drilldown/artifacts.txt"
    if test "$1" = --cache; then
        command -v javac >/dev/null
        fetch_jar 1f916d052a3f8c0c10951f343f043f176ff2d3c2f9e380e15f0be673c5e67c48 \
            com/github/ben-manes/caffeine/caffeine/3.3.1/caffeine-3.3.1
        set -- "$jars" --cache
    else
        set -- "$jars"
    fi
else
    set --
fi
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$check" "$binary" "$base" "$aio" "$@"
