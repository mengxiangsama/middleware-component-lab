#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/public-price.XXXXXXXX")
trap 'rm -f -- "$work/caffeine.jar"; rmdir -- "$work"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if [ -n "${CAFFEINE_JAR:-}" ]; then
    cp -- "$CAFFEINE_JAR" "$work/caffeine.jar"
else
    curl -q -fsSL --max-time 90 --proto '=https' \
        https://repo.maven.apache.org/maven2/com/github/ben-manes/caffeine/caffeine/3.3.1/caffeine-3.3.1.jar \
        -o "$work/caffeine.jar"
fi
expected=1f916d052a3f8c0c10951f343f043f176ff2d3c2f9e380e15f0be673c5e67c48
if command -v sha256sum >/dev/null 2>&1; then
    result=$(sha256sum "$work/caffeine.jar")
else
    result=$(shasum -a 256 "$work/caffeine.jar")
fi
if [ "${result%% *}" != "$expected" ]; then
    echo 'Caffeine 3.3.1 checksum mismatch' >&2
    exit 1
fi

java --class-path "$work/caffeine.jar" "$root/Verify.java"
java --class-path "$work/caffeine.jar" "$root/TimedPrice.java"
