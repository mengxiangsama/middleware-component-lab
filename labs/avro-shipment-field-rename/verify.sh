#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/avro-shipment-rename.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
base=https://repo.maven.apache.org/maven2
for gav in \
  org/apache/avro/avro/1.12.2 \
  com/fasterxml/jackson/core/jackson-core/2.22.1 \
  com/fasterxml/jackson/core/jackson-databind/2.22.1 \
  com/fasterxml/jackson/core/jackson-annotations/2.22 \
  org/slf4j/slf4j-api/2.0.18 \
  org/slf4j/slf4j-nop/2.0.18
do
  v=${gav##*/}; path=${gav%/*}; name=${path##*/}
  curl -fLsS --max-time 20 "$base/$gav/$name-$v.jar" -o "$tmp/$name.jar"
done
cp=$(printf '%s:' "$tmp"/*.jar)
java --class-path "${cp%:}" "$here/Verify.java"
