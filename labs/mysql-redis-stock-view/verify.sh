#!/bin/sh
set -eu
unset PYTHONOPTIMIZE
case "$#:${1:-}" in
  0:) runner=verify.py ;;
  1:--rdb-recovery) runner=verify_rdb_recovery.py ;;
  1:--warehouse-vector) runner=verify_warehouse.py ;;
  1:--warehouse-repair) runner=verify_warehouse_repair.py ;;
  1:--warehouse-roster) runner=verify_roster.py ;;
  1:--warehouse-retention) runner=verify_retention.py ;;
  1:--warehouse-refill) runner=verify_warehouse_refill.py ;;
  1:--warehouse-transfer) runner=verify_transfer.py ;;
  1:--jetstream|1:--jetstream-puback) runner=verify_jetstream.py ;;
  1:--jetstream-tcp) runner=verify_disconnect.py ;;
  *) echo "usage: $0 [--rdb-recovery|--warehouse-vector|--warehouse-refill|--warehouse-repair|--warehouse-roster|--warehouse-retention|--warehouse-transfer|--jetstream|--jetstream-puback|--jetstream-tcp]" >&2; exit 2 ;;
esac
mode=${1:-}
test "$(id -u)" -ne 0
platform="$(uname -s):$(uname -m)"
case "$platform" in
    Linux:x86_64) verify_sha256() { sha256sum -c -; } ;;
    Darwin:arm64) verify_sha256() { shasum -a 256 -c -; } ;;
    *) echo "Requires Linux x86_64 or macOS arm64" >&2; exit 2 ;;
esac
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-redis-stock.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
if test "$platform" = Darwin:arm64; then
    . "$here/mysql-macos-env.sh"
else
    . "$here/mysql-env.sh"
    binary=$server/usr/sbin/mysqld
    base=$server/usr
fi
if test -n "${LAB_REDIS_SERVER:-}"; then
    redis=$LAB_REDIS_SERVER
else
    archive=redis-7.4.12.tar.gz
    curl -qfLsS --proto '=https' --connect-timeout 10 --max-time 90 "https://download.redis.io/releases/$archive" -o "$tmp/$archive"
    (cd "$tmp"; printf '%s  %s\n' 56588ee1648539556f2b6cf4e873e3734afbbe40fa952fec2fcd6b6d7dae2924 "$archive" | verify_sha256
     tar xzf "$archive"
     export CLANG_MODULE_CACHE_PATH="$tmp/module-cache"
     if ! make -C redis-7.4.12 -j4 MALLOC=libc BUILD_TLS=no OPTIMIZATION=-O1 redis-server >redis-build.log 2>&1; then
         tail -65 redis-build.log; exit 1
     fi)
    redis=$tmp/redis-7.4.12/src/redis-server
fi
if test -n "${LAB_REDISPY_DIR:-}"; then
    redis_driver=$LAB_REDISPY_DIR
else
    redis_driver=$tmp/redis-driver
    python3 -m pip --disable-pip-version-check install --no-cache-dir --only-binary=:all: \
        --retries 1 --timeout 12 --target "$redis_driver" 'redis==5.2.1'
fi
nats_driver= nats_lab=
if test "$runner" = verify_jetstream.py || test "$runner" = verify_disconnect.py; then
    nats_lab=$(CDPATH= cd -- "$lab/../nats-mysql-order-timeout" && pwd)
    . "$nats_lab/nats-env.sh"
    set -- "$nats_server"
    if test "$mode" = --jetstream-puback; then set -- "$@" "$mode"; fi
else
    set --
fi
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$redis_driver${nats_driver:+:$nats_driver:$nats_lab}" python3 -B "$lab/$runner" \
    "$binary" "$base" "$aio" "$redis" "$@"
