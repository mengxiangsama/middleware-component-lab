#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/snakeyaml-route-types.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
url=https://repo.maven.apache.org/maven2/org/snakeyaml/snakeyaml-engine/2.10/snakeyaml-engine-2.10.jar
curl -fLsS --max-time 25 "$url" -o "$tmp/snakeyaml-engine.jar"
java -cp "$tmp/snakeyaml-engine.jar" "$here/Verify.java"
