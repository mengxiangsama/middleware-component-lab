#!/bin/sh
set -eu
test "$#" -eq 0
test "$(id -u)" != 0
test "$(uname -m)" = x86_64
test "$(uname -s)" = Linux
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/redis-pg-shipment.XXXXXXXX")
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
        printf '%s  %s\n' 56588ee1648539556f2b6cf4e873e3734afbbe40fa952fec2fcd6b6d7dae2924 "$archive" | sha256sum -c -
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
    base=https://repo.maven.apache.org/maven2/io/zonky/test/postgres/embedded-postgres-binaries-linux-amd64/17.8.0
    name=embedded-postgres-binaries-linux-amd64-17.8.0.jar
    curl -fLsS --connect-timeout 12 --max-time 40 "$base/$name" -o "$tmp/$name"
    (cd "$tmp"; printf '%s  %s\n' 5a57b56942ed55dcbbec750d22369655e64f9c1c92f40a7e0ff1c66597271810 "$name" | sha256sum -c -; unzip -q "$name" -d package)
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
PYTHONPATH="$driver" PYTHONNOUSERSITE=1 python3 -B "$here/run_lab.py" "$pg" "$tmp" "$redis" "$cli"
