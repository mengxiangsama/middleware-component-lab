#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/nginx-catalog-cache-vary.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
version=1.28.0
archive="$tmp/nginx-$version.tar.gz"
curl -fsSL --proto '=https' --proto-redir '=https' --connect-timeout 15 --max-time 75 \
  "https://nginx.org/download/nginx-$version.tar.gz" -o "$archive"
tar -xzf "$archive" -C "$tmp"
src="$tmp/nginx-$version"
if ! (cd "$src"; ./configure --without-http_rewrite_module --without-http_gzip_module && make -j "${JOBS:-6}") >"$tmp/build.log" 2>&1; then
  tail -n 45 "$tmp/build.log" >&2
  exit 1
fi
"$src/objs/nginx" -v
mkdir "$tmp/proxy"
python3 -B "$here/verify.py" "$src/objs/nginx" "$tmp/proxy"
