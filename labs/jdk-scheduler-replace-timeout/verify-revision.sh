#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/deadline.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT TERM HUP
jar=$tmp/sqlite.jar
curl -fsSL --max-time 40 https://repo.maven.apache.org/maven2/org/xerial/sqlite-jdbc/3.50.3.0/sqlite-jdbc-3.50.3.0.jar -o "$jar"
printf '%s  %s\n' a3f53a2aa15ae9425a9e793bbe9c8e5288febeb4b65ef5c1a4e80d4c2045cf08 "$jar" | shasum -a 256 -c -
java -Djava.io.tmpdir="$tmp" -Dorg.sqlite.tmpdir="$tmp" -cp "$jar" "$here/RevisedDeadline.java" "$tmp/orders.db"
