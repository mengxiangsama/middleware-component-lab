#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/jetty-drain.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
base=https://repo.maven.apache.org/maven2
for gav in \
  org/eclipse/jetty/jetty-server/12.1.15 \
  org/eclipse/jetty/jetty-http/12.1.15 \
  org/eclipse/jetty/jetty-io/12.1.15 \
  org/eclipse/jetty/jetty-util/12.1.15 \
  org/slf4j/slf4j-api/2.0.17 \
  org/slf4j/slf4j-nop/2.0.17
do
  v=${gav##*/}; path=${gav%/*}; name=${path##*/}
  curl -fLsS --max-time 20 "$base/$gav/$name-$v.jar" -o "$tmp/$name.jar"
done
cp=$(printf '%s:' "$tmp"/*.jar)
java --class-path "${cp%:}" "$here/Verify.java"
