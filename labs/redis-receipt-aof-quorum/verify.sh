#!/bin/sh
set -eu
case "$#:${1:-}" in 0:|1:--recovery) ;; *) exit 2 ;; esac
python3 -B -c 'if not __debug__: raise SystemExit("run without Python optimization")'
if [ "${1:-}" = --recovery ]; then
    python3 -B -c 'import redis; assert redis.__version__ == "6.4.0"'
fi
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/redis-receipt-aof.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
archive="$tmp/redis.tar.gz"
curl -qfsSL --proto "=https" --connect-timeout 10 --max-time 30 https://download.redis.io/releases/redis-7.4.12.tar.gz -o "$archive"
if command -v sha256sum >/dev/null 2>&1; then
    checksum() { sha256sum -c -; }
else
    checksum() { shasum -a 256 -c -; }
fi
printf '%s  %s\n' 56588ee1648539556f2b6cf4e873e3734afbbe40fa952fec2fcd6b6d7dae2924 "$archive" | checksum
tar -xf "$archive" -C "$tmp"
src="$tmp/redis-7.4.12/src"
if ! make -s -C "$src" -j4 MALLOC=libc OPTIMIZATION=-O1 redis-server redis-cli >"$tmp/build.log" 2>&1; then
  tail -50 "$tmp/build.log" >&2
  exit 1
fi
python3 -B "$here/verify.py" "$src/redis-server" "$src/redis-cli" "$tmp"
if [ "${1:-}" = --recovery ]; then
    python3 -B "$here/verify_restart.py" "$src/redis-server" "$src/redis-cli" "$tmp"
fi
