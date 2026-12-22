#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/caffeine-quote-expiry.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
cd "$tmp"
jar=caffeine-3.2.3.jar
curl -q -fLsS --max-time 90 "https://repo.maven.apache.org/maven2/com/github/ben-manes/caffeine/caffeine/3.2.3/$jar" -o "$jar"
printf '%s  %s\n' 'ca70c90a5d1ce1511880ce9c93d4ad22108f61111d3daf91eb52762b571bd179' "$jar" | sha256sum -c -
java -cp "$jar" "$root/Verify.java"
