#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/commons-config-reload.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
base=https://repo.maven.apache.org/maven2
for gav in \
  org/apache/commons/commons-configuration2/2.15.1 \
  org/apache/commons/commons-lang3/3.20.0 \
  org/apache/commons/commons-text/1.15.0 \
  commons-logging/commons-logging/1.3.6 \
  commons-io/commons-io/2.22.0 \
  commons-beanutils/commons-beanutils/1.11.0 \
  commons-collections/commons-collections/3.2.2
do
  v=${gav##*/}
  path=${gav%/*}
  name=${path##*/}
  curl -fLsS --max-time 20 "$base/$gav/$name-$v.jar" -o "$tmp/$name.jar"
done
cp=$(printf '%s:' "$tmp"/*.jar)
java --class-path "${cp%:}" "$here/Verify.java" "$tmp"
