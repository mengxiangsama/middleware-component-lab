#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/label-queue.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
tmp=$(CDPATH= cd -- "$tmp" && pwd)

if [ -n "${H2_JAR:-}" ]; then
    cp -- "$H2_JAR" "$tmp/h2.jar"
else
    curl -q -fsSL --proto '=https' --max-time 60 \
        https://repo.maven.apache.org/maven2/com/h2database/h2/2.4.240/h2-2.4.240.jar \
        -o "$tmp/h2.jar"
fi
if command -v sha256sum >/dev/null 2>&1; then
    actual=$(sha256sum < "$tmp/h2.jar")
else
    actual=$(shasum -a 256 < "$tmp/h2.jar")
fi
if [ "${actual%% *}" != 29b70e427cc1c40cdc376283adbb0cc62853073797bb5fe5761f81fe73d57ce0 ]; then
    echo 'H2 2.4.240 checksum mismatch' >&2
    exit 1
fi

javac --release 21 --add-modules jdk.httpserver -d "$tmp" "$lab/LabelQueue.java" "$lab/VerifyQueue.java"
for mode in exercise reopen; do
    java --add-modules jdk.httpserver -cp "$tmp:$tmp/h2.jar" VerifyQueue "$mode" "$tmp/db" "$lab/schema.sql"
done
