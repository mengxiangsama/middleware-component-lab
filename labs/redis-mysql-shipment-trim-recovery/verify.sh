#!/bin/sh
set -eu
case "${1:-}" in
    "") checker=verify_trim.py ;;
    --restart) checker=verify_restart.py ;;
    --claim-cursor) checker=verify_cursor.py ;;
    --rdb) checker=verify_rdb.py ;;
    *) echo "Usage: $0 [--restart | --claim-cursor | --rdb]" >&2; exit 2 ;;
esac
test "$#" -le 1
test "$(id -u)" -ne 0
platform="$(uname -s):$(uname -m)"
case "$platform" in
    Linux:x86_64) verify_sha256() { sha256sum -c -; } ;;
    Darwin:arm64) verify_sha256() { shasum -a 256 -c -; } ;;
    *) echo "Requires Linux x86_64 or macOS arm64" >&2; exit 2 ;;
esac
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/ship-trim.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
if [ -n "${LAB_REDIS_SERVER:-}" ] && [ -n "${LAB_REDIS_CLI:-}" ]; then
    redis=$LAB_REDIS_SERVER
    cli=$LAB_REDIS_CLI
else
    archive=redis-7.4.12.tar.gz
    curl -fLsS --connect-timeout 10 --max-time 45 "https://download.redis.io/releases/$archive" -o "$tmp/$archive"
    (
        cd "$tmp"
        printf '%s  %s\n' 56588ee1648539556f2b6cf4e873e3734afbbe40fa952fec2fcd6b6d7dae2924 "$archive" | verify_sha256
        tar -xzf "$archive"
        export CLANG_MODULE_CACHE_PATH="$tmp/module-cache"
        if ! make -C redis-7.4.12 -j4 MALLOC=libc BUILD_TLS=no OPTIMIZATION=-O1 redis-server redis-cli > redis-build.log 2>&1; then
            tail -60 redis-build.log >&2
            exit 1
        fi
    )
    redis=$tmp/redis-7.4.12/src/redis-server
    cli=$tmp/redis-7.4.12/src/redis-cli
fi
test -x "$redis"
test -x "$cli"
if [ "$platform" = Darwin:arm64 ]; then
    . "$here/mysql-macos-env.sh"
else
    . "$here/mysql-env.sh"
    binary=$server/usr/sbin/mysqld
    base=$server/usr
fi
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$checker" \
    "$binary" "$base" "$aio" "$redis" "$cli" "$tmp"
