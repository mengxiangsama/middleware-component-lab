#!/bin/sh
set -eu
test "$#" -le 1 || exit 2
case "${1:-}" in ""|--cutover|--restart|--publishers|--postings) ;; *) echo 'Usage: verify.sh [--cutover|--restart|--publishers|--postings]' >&2; exit 2 ;; esac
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
if test -n "${1:-}"; then
    javac -encoding UTF-8 -cp "$temp/*:$temp/classes" -d "$temp/classes" \
        "$lab/TitleCatalog.java" "$lab/VerifyCutover.java"
    java -cp "$temp/*:$temp/classes" VerifyCutover "$temp"
fi
if test "${1:-}" = --restart || test "${1:-}" = --publishers || test "${1:-}" = --postings; then
    javac -encoding UTF-8 -cp "$temp/*:$temp/classes" -d "$temp/classes" "$lab/VerifyRestart.java" "$lab/CatalogRelease.java"
    mkdir "$temp/restart"
    phase() {
        code=0
        java -cp "$temp/*:$temp/classes" VerifyRestart "$temp/restart" "$1" || code=$?
        if test "$code" -ne "${2:-0}"; then
            echo "unexpected exit $code in $1" >&2
            exit 1
        fi
    }
    phase initial
    phase advance
    phase before 71
    phase restart-before
    phase after 72
    phase restart-after
    phase damage
    phase repair
    phase final
fi
if test "${1:-}" = --publishers || test "${1:-}" = --postings; then
    javac -encoding UTF-8 -cp "$temp/*:$temp/classes" -d "$temp/classes" "$lab/VerifyPublishers.java"
    mkdir "$temp/publishers"
    java -cp "$temp/*:$temp/classes" VerifyPublishers "$temp/publishers"
    java -cp "$temp/*:$temp/classes" VerifyPublishers "$temp/publishers" reopen
fi
if test "${1:-}" = --postings; then
    javac -encoding UTF-8 -cp "$temp/*:$temp/classes" -d "$temp/classes" "$lab/VerifyPostings.java"
    mkdir "$temp/postings"
    for step in publish repair reopen; do
        java -cp "$temp/*:$temp/classes" VerifyPostings "$temp/postings" "$step"
    done
fi
