#!/bin/sh
set -eu
case "${1-}" in
    "") entry=verify_mysql_projection.py ;;
    --worker-crash) entry=verify_projection_crash.py ;;
    *) exit 2 ;;
esac
test "$#" -le 1
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-meili-projection.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
binary=${LAB_MEILI_BINARY:-"$tmp/meilisearch"}
if [ -z "${LAB_MEILI_BINARY:-}" ]; then
    curl -fLsS --retry 1 --max-time 120 \
      https://github.com/meilisearch/meilisearch/releases/download/v1.58.0/meilisearch-linux-amd64 -o "$binary"
    chmod 700 "$binary"
fi
printf '%s  %s\n' 5e217e1694450455dc557c3719a00472e567957e4fbc3bd82de2762ded2155b7 "$binary" | sha256sum -c -
PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$lab/$entry" \
    "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$binary"
