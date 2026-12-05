#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/netty-watermark.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
base=https://repo.maven.apache.org/maven2/io/netty
version=4.2.21.Final
set --
for n in netty-common netty-buffer netty-transport netty-resolver; do
    set -- "$@" -o "$tmp/$n.jar" "$base/$n/$version/$n-$version.jar"
done
curl --parallel --parallel-max 4 --fail-early -fLsS --connect-timeout 8 --max-time 25 "$@"
java -cp "$tmp/*" "$here/Verify.java"
