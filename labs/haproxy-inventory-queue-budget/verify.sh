#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/haproxy-queue-budget.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
git -c advice.detachedHead=false clone -q --depth 1 --branch v3.2.0 https://github.com/haproxy/haproxy.git "$tmp/src"
test "$(git -C "$tmp/src" rev-parse HEAD)" = e134140d282c006417945d78e7964cc8fa14586a
if ! make -C "$tmp/src" -j "${JOBS:-4}" TARGET=linux-glibc >"$tmp/build.log" 2>&1; then
  tail -20 "$tmp/build.log" >&2
  exit 1
fi
TMPDIR="$tmp" python3 -B "$here/verify.py" "$tmp/src/haproxy" "$tmp"
