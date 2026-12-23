#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
temp=$(mktemp -d "${TMPDIR:-/tmp}/logback-async-key-values.XXXXXXXX")
trap 'rm -rf -- "$temp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
jars=${LAB_LOGBACK_JARS:-$temp}
if test -z "${LAB_LOGBACK_JARS:-}"; then
  base=https://repo.maven.apache.org/maven2
  logback=1.5.38
  slf4j=2.0.17
  curl --parallel --parallel-max 3 --fail-early -fLsS --connect-timeout 10 --max-time 20 \
    -o "$temp/logback-classic-$logback.jar" "$base/ch/qos/logback/logback-classic/$logback/logback-classic-$logback.jar" \
    -o "$temp/logback-core-$logback.jar" "$base/ch/qos/logback/logback-core/$logback/logback-core-$logback.jar" \
    -o "$temp/slf4j-api-$slf4j.jar" "$base/org/slf4j/slf4j-api/$slf4j/slf4j-api-$slf4j.jar"
fi
(cd "$jars"; sha256sum -c "$here/SHA256SUMS")
java -cp "$jars/*" "$here/Verify.java"
