#!/bin/sh
set -eu
lab=$(CDPATH='' cd "$(dirname "$0")" && pwd)
temp=$(mktemp -d "${TMPDIR:-/tmp}/lucene-smartcn.XXXXXX")
cleanup() {
    rm -f -- "$temp"/lucene-core.jar "$temp"/lucene-analysis-common.jar "$temp"/lucene-analysis-smartcn.jar
    rmdir -- "$temp"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
for jar in lucene-core lucene-analysis-common lucene-analysis-smartcn; do
    curl -fLsS --retry 1 --connect-timeout 8 --max-time 20 \
        "https://repo.maven.apache.org/maven2/org/apache/lucene/$jar/10.6.0/$jar-10.6.0.jar" \
        -o "$temp/$jar.jar"
done
java -cp "$temp/*" "$lab/Verify.java"
