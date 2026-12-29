#!/bin/sh
set -eu
lab=$(CDPATH='' cd "$(dirname "$0")" && pwd)
dir=$(mktemp -d "${TMPDIR:-/tmp}/caffeine-quote-caller-budget.XXXXXX")
trap 'rm -f -- "$dir"/caffeine.jar; rmdir -- "$dir"' EXIT
trap 'exit 1' HUP INT TERM
curl -fLsS --retry 1 --connect-timeout 8 --max-time 120 \
    https://repo.maven.apache.org/maven2/com/github/ben-manes/caffeine/caffeine/3.3.1/caffeine-3.3.1.jar \
    -o "$dir/caffeine.jar"
java -cp "$dir/caffeine.jar" "$lab/Verify.java"
java -cp "$dir/caffeine.jar" "$lab/HttpQuote.java"
