#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/lucene-stock-count.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
base=https://repo.maven.apache.org/maven2/org/apache/lucene
for dep in lucene-core lucene-analysis-common; do
    curl -fLsS --max-time 25 "$base/$dep/10.6.0/$dep-10.6.0.jar" -o "$tmp/$dep.jar"
done
java --class-path "$tmp/*" "$lab/Verify.java"
