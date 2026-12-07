#!/usr/bin/env bash
set -euo pipefail
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
tmp="$(mktemp -d "${TMPDIR:-/tmp}/redis-cart-field.XXXXXXXX")"
trap 'rm -rf -- "$tmp"' EXIT
trap "exit 143" TERM
trap "exit 130" INT
version=8.4.9
hash=907f2d4f0999a0162639da9eed5bab35df1e331a494ce63f3041cba096970e0b
archive="$tmp/redis-$version.tar.gz"
curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
  --connect-timeout 15 --max-time 120 "https://download.redis.io/releases/redis-$version.tar.gz" -o "$archive"
printf '%s  %s\n' "$hash" "$archive" | sha256sum --check --status
tar -xzf "$archive" -C "$tmp"
source_dir="$tmp/redis-$version"
if ! make -C "$source_dir/src" -j "${JOBS:-4}" MALLOC=libc REDIS_CFLAGS= REDIS_LDFLAGS= \
    OPTIMIZATION=-O2 redis-server redis-cli >"$tmp/build.log" 2>&1; then
  tail -n 50 "$tmp/build.log" >&2
  exit 1
fi
python3 "$here/verify.py" "$source_dir/src/redis-server" "$source_dir/src/redis-cli" "$tmp" "$version"
