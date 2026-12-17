#!/bin/sh
set -eu
case "$#:${1:-}" in
    0:) mode="" ;;
    1:--worker-exit|1:--commit-link) mode=$1 ;;
    *) echo "usage: verify.sh [--worker-exit|--commit-link]" >&2; exit 2 ;;
esac
test "$(id -u)" != 0
umask 077
case "$(uname -s)-$(uname -m)" in
    Linux-x86_64)
        target=linux-amd64
        checksum=5a57b56942ed55dcbbec750d22369655e64f9c1c92f40a7e0ff1c66597271810 ;;
    Darwin-arm64)
        target=darwin-arm64v8
        checksum=19022eadefcbb09274519e88daa3cf3f5888d5fdd96beaf63922285970e6adc3 ;;
    *) echo "requires Linux x86_64 or macOS arm64" >&2; exit 1 ;;
esac
check_archive() {
    python3 -B - "$1" "$2" <<'PY_HASH'
import hashlib
from pathlib import Path
import sys
if hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest() != sys.argv[2]:
    raise SystemExit("archive checksum mismatch")
PY_HASH
}
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/redis-pg-shipment.XXXXXXXX")
cleanup() {
    if test -e "$tmp/data/postmaster.pid"; then
        echo "PostgreSQL shutdown unconfirmed, keeping private test directory" >&2
        return
    fi
    rm -rf -- "$tmp"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

if [ -n "${LAB_REDIS_SERVER:-}" ] && [ -n "${LAB_REDIS_CLI:-}" ]; then
    redis=$LAB_REDIS_SERVER
    cli=$LAB_REDIS_CLI
else
    archive=redis-7.4.12.tar.gz
    curl -q -fLsS --proto '=https' --connect-timeout 15 --max-time 90 "https://download.redis.io/releases/$archive" -o "$tmp/$archive"
    (
        cd "$tmp"
        check_archive "$archive" 56588ee1648539556f2b6cf4e873e3734afbbe40fa952fec2fcd6b6d7dae2924
        tar -xzf "$archive"
        if ! make -C redis-7.4.12 -j4 MALLOC=libc BUILD_TLS=no OPTIMIZATION=-O1 redis-server redis-cli > redis-build.log 2>&1; then
            tail -60 redis-build.log >&2
            exit 1
        fi
    )
    redis=$tmp/redis-7.4.12/src/redis-server
    cli=$tmp/redis-7.4.12/src/redis-cli
fi
if [ -n "${LAB_PG_ROOT:-}" ] && [ -n "${LAB_PSYCOPG_DIR:-}" ]; then
    pg=$LAB_PG_ROOT
    driver=$LAB_PSYCOPG_DIR
else
    artifact=embedded-postgres-binaries-$target
    base=https://repo.maven.apache.org/maven2/io/zonky/test/postgres/$artifact/17.8.0
    name=$artifact-17.8.0.jar
    curl -q -fLsS --proto '=https' --connect-timeout 15 --max-time 90 "$base/$name" -o "$tmp/$name"
    check_archive "$tmp/$name" "$checksum"
    unzip -q "$tmp/$name" -d "$tmp/package"
    set -- "$tmp"/package/*.txz
    test "$#" -eq 1
    test -f "$1"
    mkdir "$tmp/server"
    tar -xJf "$1" -C "$tmp/server"
    pg=$tmp/server
    driver=$tmp/deps
    python3 -m pip --disable-pip-version-check install --only-binary=:all: --no-cache-dir --retries 1 --timeout 15 --target "$driver" -r "$here/../postgres-shipment-check-not-valid/requirements.txt"
fi
test -x "$redis"
test -x "$cli"
test -x "$pg/bin/postgres"
set --
if [ "$mode" = --commit-link ]; then
    case "$target" in
        darwin-arm64v8)
            suffix=darwin-arm64
            digest=21e5d0cbfc4af6e9967f617ee7a1645fa26181220fee3961630311a8de14705c ;;
        linux-amd64)
            suffix=linux-amd64
            digest=bf529e8bb9a05cd293f45a3f1d0aa66ff9469680dcdca7e0ebeae21f1b83de89 ;;
    esac
    tox=${LAB_TOXIPROXY_SERVER:-$tmp/toxiproxy-server}
    if [ -z "${LAB_TOXIPROXY_SERVER:-}" ]; then
        url=https://github.com/Shopify/toxiproxy/releases/download/v2.13.0/toxiproxy-server-$suffix
        curl -q -fLsS --proto '=https' --connect-timeout 15 --max-time 240 "$url" -o "$tox"
    fi
    check_archive "$tox" "$digest"
    if [ -z "${LAB_TOXIPROXY_SERVER:-}" ]; then chmod 700 "$tox"; fi
    test -x "$tox"
    set -- "$mode" "$tox"
elif [ -n "$mode" ]; then
    set -- "$mode"
fi
# No ambient libpq service, address overrides or redis-cli authentication.
env -i PATH="$PATH" HOME="$tmp" LC_ALL=C PYTHONPATH="$driver" PYTHONNOUSERSITE=1 \
    python3 -B "$here/run_lab.py" "$pg" "$tmp" "$redis" "$cli" "$@"
