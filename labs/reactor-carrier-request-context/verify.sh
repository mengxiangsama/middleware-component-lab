#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/reactor-carrier-context.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
base=https://repo.maven.apache.org/maven2
curl -fLsS --max-time 23 "$base/io/projectreactor/reactor-core/3.9.0/reactor-core-3.9.0.jar" -o "$tmp/reactor-core.jar"
curl -fLsS --max-time 23 "$base/org/reactivestreams/reactive-streams/1.0.4/reactive-streams-1.0.4.jar" -o "$tmp/reactive-streams.jar"
java --class-path "$tmp/*" "$lab/Verify.java"
