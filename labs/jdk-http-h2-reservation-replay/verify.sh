#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/jdk-h2-reservation.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
url=https://repo.maven.apache.org/maven2/com/h2database/h2/2.3.232/h2-2.3.232.jar
if [ -n "${H2_JAR:-}" ]; then
    cp "$H2_JAR" "$work/h2.jar"
else
    curl -fLsS --retry 2 --max-time 30 "$url" -o "$work/h2.jar"
fi
(cd "$work"
    digest=8dae62d22db8982c3dcb3826edb9c727c5d302063a67eef7d63d82de401f07d3
    if command -v sha256sum >/dev/null; then
        printf '%s  h2.jar\n' "$digest" | sha256sum -c -
    else
        printf '%s  h2.jar\n' "$digest" | shasum -a 256 -c -
    fi
)
java --add-modules jdk.httpserver --class-path "$work/h2.jar" "$here/Verify.java" "$work"
