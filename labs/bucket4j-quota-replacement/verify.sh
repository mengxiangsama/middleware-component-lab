#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/bucket4j-reload.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
url=https://repo.maven.apache.org/maven2/com/bucket4j/bucket4j_jdk17-core/8.23.0/bucket4j_jdk17-core-8.23.0.jar
curl -fLsS --max-time 25 "$url" -o "$tmp/bucket4j.jar"
java -cp "$tmp/bucket4j.jar" "$here/Verify.java"
