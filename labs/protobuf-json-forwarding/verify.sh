#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/protobuf-json-bridge.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
base=https://repo.maven.apache.org/maven2
set --
for gav in \
  com/google/protobuf/protobuf-java/4.33.2 \
  com/google/protobuf/protobuf-java-util/4.33.2 \
  com/google/code/gson/gson/2.8.9 \
  com/google/code/findbugs/jsr305/3.0.2 \
  com/google/errorprone/error_prone_annotations/2.18.0
do
  v=${gav##*/}; n=${gav%/*}; n=${n##*/}
  set -- "$@" -o "$tmp/$n.jar" "$base/$gav/$n-$v.jar"
done
curl --parallel --parallel-max 4 --fail-early -fLsS --connect-timeout 8 --max-time 25 "$@"
java -cp "$tmp/*" "$here/Verify.java"
