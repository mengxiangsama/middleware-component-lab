#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/h2-fixture-life.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
v=2.5.252
curl -fLsS --max-time 23 "https://repo.maven.apache.org/maven2/com/h2database/h2/$v/h2-$v.jar" -o "$tmp/h2.jar"
java --class-path "$tmp/h2.jar" "$lab/Verify.java"
