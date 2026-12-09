#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/ch-visit-22.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
[ "$(uname -s)/$(uname -m)" = Linux/x86_64 ] || { echo "Requires Linux x86_64" >&2; exit 1; }
asset=clickhouse-common-static-22.8.5.29-amd64
checksum=b4128c3adee90bf6e2944961397952e819a120d7a594e2fcb8448fb1f945717f3175d0d238cd4ddf4a9ec9285759dcae148ef3700bbe15b083e53a5b9c16c084
archive=${LAB_CH_ARCHIVE:-"$tmp/$asset.tgz"}
if [ -z "${LAB_CH_ARCHIVE:-}" ]; then
    curl -fsSL --retry 1 --max-time 120 "https://packages.clickhouse.com/tgz/lts/$asset.tgz" -o "$archive"
fi
printf '%s  %s\n' "$checksum" "$archive" | sha512sum -c -
tar -xf "$archive" -C "$tmp" "${asset%-amd64}/usr/bin/clickhouse"
python3 -B "$here/verify_server.py" "$tmp/${asset%-amd64}/usr/bin/clickhouse" "$tmp/instance"
