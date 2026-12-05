#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/h2-refund-line.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
url=https://repo.maven.apache.org/maven2/com/h2database/h2/2.3.232/h2-2.3.232.jar
curl -fLsS --max-time 20 "$url" -o "$tmp/h2.jar"
java --class-path "$tmp/h2.jar" "$here/Verify.java" "$here/schema.sql"
