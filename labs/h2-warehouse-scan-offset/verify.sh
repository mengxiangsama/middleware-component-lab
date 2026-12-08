#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
temp=$(mktemp -d "${TMPDIR:-/tmp}/h2-scan-time.XXXXXXXX")
trap 'rm -rf -- "$temp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
if test -n "${LAB_H2_JAR:-}"; then
  jar=$LAB_H2_JAR
else
  jar=$temp/h2.jar
  curl -fLsS --max-time 22 https://repo.maven.apache.org/maven2/com/h2database/h2/2.5.252/h2-2.5.252.jar -o "$jar"
fi
printf '%s  %s\n' 90b11dc413da82070ef15fc943282c1408e6ffd34fa68998335fea8603b5ff20 "$jar" | sha256sum -c -
java --class-path "$jar" "$here/Verify.java"
