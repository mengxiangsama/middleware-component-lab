#!/bin/sh
set -eu
lab=$(CDPATH='' cd "$(dirname "$0")" && pwd)
dir=$(mktemp -d "${TMPDIR:-/tmp}/caffeine-version.XXXXXXXX")
trap 'rm -rf -- "$dir"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
curl -q -fsSL --connect-timeout 8 --max-time 90 \
    https://repo.maven.apache.org/maven2/com/github/ben-manes/caffeine/caffeine/3.3.1/caffeine-3.3.1.jar \
    -o "$dir/caffeine.jar"
printf '%s  %s\n' 1f916d052a3f8c0c10951f343f043f176ff2d3c2f9e380e15f0be673c5e67c48 "$dir/caffeine.jar" | sha256sum -c -
java -cp "$dir/caffeine.jar" "$lab/Verify.java"
