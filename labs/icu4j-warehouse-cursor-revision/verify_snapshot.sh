#!/bin/sh
set -eu
lab=$(CDPATH='' cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/warehouse-snapshot.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

# Optional pre-downloaded artifacts are only read. Pin both paths to the same versions.
artifact() {
    if [ -n "$1" ]; then
        cp "$1" "$tmp/$2"
    else
        curl -qfsSL --http1.1 --connect-timeout 8 --max-time 60 --retry 1 --retry-all-errors \
            "https://repo.maven.apache.org/maven2/$3/$2" -o "$tmp/$2"
    fi
    actual=$(shasum -a 256 "$tmp/$2")
    if [ "${actual%% *}" != "$4" ]; then
        echo "Unexpected digest for $2" >&2
        exit 1
    fi
}

artifact "${ICU4J_JAR:-}" icu4j-79.1.jar com/ibm/icu/icu4j/79.1 \
    28b292e60d0d00c496bae88a15b2615f89f781be13670aeac9dc90f189570e07
artifact "${H2_JAR:-}" h2-2.5.252.jar com/h2database/h2/2.5.252 \
    90b11dc413da82070ef15fc943282c1408e6ffd34fa68998335fea8603b5ff20
cp="$tmp:$tmp/icu4j-79.1.jar:$tmp/h2-2.5.252.jar"
javac -encoding UTF-8 -cp "$cp" -d "$tmp" \
    "$lab/Verify.java" "$lab/Snapshot.java" "$lab/VerifySnapshot.java"
java -cp "$cp" VerifySnapshot first "$tmp"
java -cp "$cp" VerifySnapshot resume "$tmp"
