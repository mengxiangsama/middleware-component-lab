#!/bin/sh
set -eu
lab=$(CDPATH='' cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/easysdk-app-timeout.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

while read -r hash gav; do
    name=${gav##*/}.jar
    curl --fail --silent --show-error --location --max-time 25 \
        "https://repo.maven.apache.org/maven2/$gav.jar" -o "$tmp/$name" ||
    curl --fail --silent --show-error --location --max-time 25 \
        "https://repo1.maven.org/maven2/$gav.jar" -o "$tmp/$name"
    printf '%s  %s\n' "$hash" "$name" | (cd "$tmp" && sha256sum -c -)
done <"$lab/artifacts.txt"

timeout 20 java -cp "$tmp/*" "$lab/Verify.java"
