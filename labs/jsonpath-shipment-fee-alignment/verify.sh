#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
stage=$(mktemp -d "${TMPDIR:-/tmp}/jsonpath-shipment-fee.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
repo=https://repo.maven.apache.org/maven2
for artifact in \
  com/jayway/jsonpath/json-path/2.10.0/json-path-2.10.0 \
  net/minidev/json-smart/2.6.0/json-smart-2.6.0 \
  net/minidev/accessors-smart/2.6.0/accessors-smart-2.6.0 \
  org/ow2/asm/asm/9.7.1/asm-9.7.1 \
  org/slf4j/slf4j-api/2.0.17/slf4j-api-2.0.17 \
  org/slf4j/slf4j-nop/2.0.17/slf4j-nop-2.0.17
do
  curl -fLsS --max-time 12 "$repo/$artifact.jar" -o "$stage/${artifact##*/}.jar"
done
java --class-path "$stage/*" "$here/Verify.java"
