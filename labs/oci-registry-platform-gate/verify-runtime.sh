#!/bin/sh
set -eu
test "$(uname -s):$(uname -m)" = Linux:x86_64
test "$#" -eq 0 || test "$#" -eq 2
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/oci-runtime.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
root=https://github.com/distribution/distribution/releases/download/v3.0.0
amd=${1:-"$tmp/amd64.tar.gz"}
arm=${2:-"$tmp/arm64.tar.gz"}
if [ "$#" -eq 0 ]; then
    curl -q -fLsS --connect-timeout 12 --max-time 90 "$root/registry_3.0.0_linux_amd64.tar.gz" -o "$amd"
    curl -q -fLsS --connect-timeout 12 --max-time 90 "$root/registry_3.0.0_linux_arm64.tar.gz" -o "$arm"
fi
printf '%s  %s\n' \
  61c9a2c0d5981a78482025b6b69728521fbc78506d68b223d4a2eb825de5ca3d "$amd" \
  6c2ee1d135626fa42e0d6fb66a0e0f42e22439e5050087d04f4c5ff53655892e "$arm" | sha256sum -c -
mkdir "$tmp/amd64" "$tmp/arm64"
tar -xzf "$amd" -C "$tmp/amd64" registry
tar -xzf "$arm" -C "$tmp/arm64" registry
TMPDIR="$tmp" python3 -B "$here/verify_runtime.py" "$tmp/amd64/registry" "$tmp/arm64/registry"
