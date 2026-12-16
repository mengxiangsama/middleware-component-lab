#!/bin/sh
set -eu
test "$#" -le 1 || exit 2
case "${1:-}" in ""|--cutover) ;; *) echo 'Usage: verify.sh [--cutover]' >&2; exit 2 ;; esac
lab=$(CDPATH='' cd "$(dirname "$0")" && pwd)
temp=$(mktemp -d "${TMPDIR:-/tmp}/lucene-smartcn.XXXXXXXX")
trap 'rm -rf -- "$temp"' EXIT
trap 'exit 1' HUP INT TERM
mkdir "$temp/classes"
while read -r checksum jar; do
    if test -n "${LAB_LUCENE_JARS:-}"; then
        cp "$LAB_LUCENE_JARS/$jar.jar" "$temp/$jar.jar"
    else
        curl -qfLsS --retry 1 --connect-timeout 8 --max-time 60 \
            "https://repo.maven.apache.org/maven2/org/apache/lucene/$jar/10.6.0/$jar-10.6.0.jar" \
            -o "$temp/$jar.jar"
    fi
    printf '%s  %s\n' "$checksum" "$jar.jar" | (
        cd "$temp"
        if command -v sha256sum >/dev/null; then sha256sum -c -; else shasum -a 256 -c -; fi
    )
done < "$lab/artifacts.txt"
javac -encoding UTF-8 -cp "$temp/*" -d "$temp/classes" "$lab/Verify.java"
java -cp "$temp/*:$temp/classes" Verify
if test "${1:-}" = --cutover; then
    javac -encoding UTF-8 -cp "$temp/*:$temp/classes" -d "$temp/classes" \
        "$lab/TitleCatalog.java" "$lab/VerifyCutover.java"
    java -cp "$temp/*:$temp/classes" VerifyCutover "$temp"
fi
