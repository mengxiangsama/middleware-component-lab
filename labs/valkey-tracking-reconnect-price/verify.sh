#!/bin/sh
set -eu
lab=$(CDPATH='' cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/tracking-reconnect.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
export TMPDIR="$tmp"
case "$#" in
  0)
    curl -qfsSL --connect-timeout 10 --max-time 90 \
        https://codeload.github.com/valkey-io/valkey/tar.gz/refs/tags/8.1.12 -o "$tmp/valkey.tar.gz"
    printf '%s  %s\n' 675bd143a4c42022f7ce10fb012a7a61e0a70b139ff166e3e63fca2bdf05027b "$tmp/valkey.tar.gz" | sha256sum -c -
    tar -xzf "$tmp/valkey.tar.gz" -C "$tmp"
    GIT_CEILING_DIRECTORIES="$tmp" make -C "$tmp/valkey-8.1.12/src" -j4 MALLOC=libc BUILD_TLS=no OPT=-O1 valkey-server
    set -- "$tmp/valkey-8.1.12/src/valkey-server"
    ;;
  1) ;;
  *) echo "usage: sh verify.sh [path/to/valkey-server]" >&2; exit 2 ;;
esac
"$1" --version | grep -F 'v=8.1.12 '
python3 -B "$lab/check.py" "$1"
