#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/jdk-h2-reservation.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
url=https://repo.maven.apache.org/maven2/com/h2database/h2/2.3.232/h2-2.3.232.jar
curl -fLsS --max-time 30 "$url" -o "$work/h2.jar"
curl -fLsS --max-time 30 "$url.sha1" -o "$work/h2.jar.sha1"
(cd "$work"; printf '%s  h2.jar\n' "$(cat h2.jar.sha1)" | sha1sum -c -)
java --add-modules jdk.httpserver --class-path "$work/h2.jar" "$here/Verify.java" "$work"
