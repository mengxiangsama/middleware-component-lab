#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/redis-cart-edit.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM
unset PYTHONOPTIMIZE
version=7.4.2
archive="redis-$version.tar.gz"
sha=4ddebbf09061cbb589011786febdb34f29767dd7f89dbe712d2b68e808af6a1f
curl -qfsSL --proto '=https' --proto-redir '=https' --retry 1 --connect-timeout 10 --max-time 100 \
    "https://download.redis.io/releases/$archive" -o "$tmp/$archive"
(cd "$tmp" && printf '%s  %s\n' "$sha" "$archive" | shasum -a 256 -c -)
tar -xzf "$tmp/$archive" -C "$tmp"
src="$tmp/redis-$version/src"
if ! make -C "$src" -j2 MALLOC=libc BUILD_TLS=no redis-server redis-cli >"$tmp/build.log" 2>&1; then
    tail -n 25 "$tmp/build.log" >&2
    exit 1
fi
python3 -B "$lab/verify.py" --server "$src/redis-server" --cli "$src/redis-cli"
