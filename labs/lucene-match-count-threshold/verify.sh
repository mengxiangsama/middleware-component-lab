#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/lucene-stock-count.XXXXXXXX")
trap 'rm -f -- "$tmp/lucene-core.jar" "$tmp/lucene-analysis-common.jar"; rmdir -- "$tmp"' EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
base=https://repo.maven.apache.org/maven2/org/apache/lucene

fetch() {
    file=$1-10.6.0.jar
    dst=$tmp/$1.jar
    if [ -n "${LUCENE_JARS:-}" ]; then
        cp -- "$LUCENE_JARS/$file" "$dst"
    else
        curl -q -fsSL --proto '=https' --max-time 65 "$base/$1/10.6.0/$file" -o "$dst"
    fi
    if command -v sha256sum >/dev/null 2>&1; then
        result=$(sha256sum < "$dst")
    else
        result=$(shasum -a 256 < "$dst")
    fi
    if [ "${result%% *}" != "$2" ]; then
        echo "$file checksum mismatch" >&2
        exit 1
    fi
}

fetch lucene-core 211424f423ff1afeb891095c2142a20a572e545906251f28b8faaa408d01f934
fetch lucene-analysis-common 7e7fc5bcb7e2fd702701cfa7f5c209f28bdaf89cb8ef0ba379255c9d7c687430
java --class-path "$tmp/*" "$lab/Verify.java"
java --class-path "$tmp/*" "$lab/SearchPages.java"
