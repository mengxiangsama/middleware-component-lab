#!/bin/sh
set -eu
case "${1:-}" in
    "") checker=verify_claim.py ;;
    --external) checker=verify_external.py ;;
    --void) checker=verify_void.py ;;
    *) echo "Usage: $0 [--void|--external]" >&2; exit 2 ;;
esac
test "$#" -le 1
test "$(id -u)" -ne 0
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-reward-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
case "$(uname -s):$(uname -m)" in
    Linux:x86_64)
        . "$here/mysql-env.sh"
        binary=$server/usr/sbin/mysqld
        base=$server/usr
        ;;
    Darwin:arm64)
        if test -n "${LAB_MYSQL_MAC_ROOT:-}"; then
            base=$LAB_MYSQL_MAC_ROOT
        else
            base=$tmp/mysql
            mkdir "$base"
            curl -fLsS --connect-timeout 10 --max-time 180 \
                https://cdn.mysql.com/Downloads/MySQL-8.0/mysql-8.0.46-macos15-arm64.tar.gz \
                -o "$tmp/mysql.tar.gz"
            (cd "$tmp" && printf '%s  %s\n' \
                6ca4a361a45f5019fbf6d500997986b4aaf6f0e30ff9c41179d1e8ecd635f3db mysql.tar.gz | shasum -a 256 -c -)
            tar -xzf "$tmp/mysql.tar.gz" --strip-components 1 -C "$base"
        fi
        binary=$base/bin/mysqld
        test -x "$binary"
        aio=$base/lib
        driver=${LAB_PYMYSQL_DIR:-$tmp/driver}
        if test -z "${LAB_PYMYSQL_DIR:-}"; then
            python3 -m pip --disable-pip-version-check install --no-cache-dir --only-binary=:all: \
                --retries 1 --timeout 12 --target "$driver" -r "$here/requirements.txt"
        fi
        ;;
    *) echo "Requires Linux x86_64 or macOS arm64" >&2; exit 2 ;;
esac
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$checker" "$binary" "$base" "$aio"
