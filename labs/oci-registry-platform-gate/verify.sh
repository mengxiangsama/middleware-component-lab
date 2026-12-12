#!/bin/sh
set -eu
test "$#" -le 1
test "$(uname -s):$(uname -m)" = Linux:x86_64
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/oci-platform.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
name=registry_3.0.0_linux_amd64.tar.gz
archive=${1:-"$tmp/$name"}
if [ "$#" -eq 0 ]; then
    curl -fLsS --connect-timeout 8 --max-time 60 \
        "https://github.com/distribution/distribution/releases/download/v3.0.0/$name" -o "$archive"
fi
printf '%s  %s\n' 61c9a2c0d5981a78482025b6b69728521fbc78506d68b223d4a2eb825de5ca3d "$archive" |
    sha256sum -c -
tar -xzf "$archive" -C "$tmp" registry
"$tmp/registry" --version
TMPDIR="$tmp" python3 -B "$here/verify.py" "$tmp/registry"
