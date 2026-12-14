#!/bin/sh
set -eu
mode=baseline
if [ "$#" -eq 1 ] && [ "$1" = --restart ]; then
    mode=restart
elif [ "$#" -eq 1 ] && [ "$1" = --crash ]; then
    mode=crash
elif [ "$#" -eq 1 ] && [ "$1" = --commit-cut ]; then
    mode=commit-cut
elif [ "$#" -ne 0 ]; then
    echo 'usage: verify.sh [--restart | --crash | --commit-cut]' >&2
    exit 2
fi
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/h2-refund-line.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
url=https://repo.maven.apache.org/maven2/com/h2database/h2/2.3.232/h2-2.3.232.jar
curl -fLsS --max-time 20 "$url" -o "$tmp/h2.jar"
mkdir "$tmp/classes"
javac --class-path "$tmp/h2.jar" -d "$tmp/classes" "$here/Verify.java" "$here/CrashRecovery.java" "$here/CommitDisconnect.java"
if [ "$mode" = commit-cut ]; then
    java -Dh2.bindAddress=127.0.0.1 --class-path "$tmp/classes:$tmp/h2.jar" CommitDisconnect "$here/schema.sql" "$tmp"
elif [ "$mode" = crash ]; then
    java --class-path "$tmp/classes:$tmp/h2.jar" CrashRecovery "$here/schema.sql" "$tmp"
elif [ "$mode" = restart ]; then
    java --class-path "$tmp/classes:$tmp/h2.jar" Verify --restart "$here/schema.sql" "$tmp/refunds"
else
    java --class-path "$tmp/classes:$tmp/h2.jar" Verify "$here/schema.sql"
fi
echo 'CLEANUP: wrapper removes H2 JAR, compiled classes and isolated file database'
