#!/bin/sh
set -eu
lab=$(CDPATH='' cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/icu-warehouse-cursor.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
curl -qfsSL --connect-timeout 8 --max-time 90 \
    https://repo.maven.apache.org/maven2/com/ibm/icu/icu4j/79.1/icu4j-79.1.jar -o "$tmp/icu4j.jar"
printf '%s  %s\n' 28b292e60d0d00c496bae88a15b2615f89f781be13670aeac9dc90f189570e07 "$tmp/icu4j.jar" | sha256sum -c -
java -cp "$tmp/icu4j.jar" "$lab/Verify.java"
