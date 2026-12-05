#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/jooq-import-savepoint.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
base=https://repo.maven.apache.org/maven2
set --
for gav in \
  org/jooq/jooq/3.21.10 \
  com/h2database/h2/2.5.252 \
  io/r2dbc/r2dbc-spi/1.0.0.RELEASE \
  org/reactivestreams/reactive-streams/1.0.4 \
  org/slf4j/slf4j-api/2.0.17 \
  org/slf4j/slf4j-nop/2.0.17
do
  v=${gav##*/}; path=${gav%/*}; name=${path##*/}
  set -- "$@" -o "$tmp/$name.jar" "$base/$gav/$name-$v.jar"
done
curl --parallel --parallel-max 4 --fail-early -fLsS --connect-timeout 8 --max-time 25 "$@"
java -Dorg.jooq.no-logo=true --class-path "$tmp/*" "$here/Verify.java"
