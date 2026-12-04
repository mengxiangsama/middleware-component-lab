#!/bin/sh
set -eu
lab=$(CDPATH='' cd "$(dirname "$0")" && pwd)
dir=$(mktemp -d "${TMPDIR:-/tmp}/hikari-warehouse-eviction.XXXXXX")
trap 'rm -f -- "$dir"/*.jar; rmdir -- "$dir"' EXIT
trap 'exit 1' HUP INT TERM
set --
for artifact in \
    com/zaxxer/HikariCP/6.3.3/HikariCP-6.3.3 \
    com/h2database/h2/2.3.232/h2-2.3.232 \
    org/slf4j/slf4j-api/2.0.17/slf4j-api-2.0.17 \
    org/slf4j/slf4j-simple/2.0.17/slf4j-simple-2.0.17
do
    set -- "$@" -o "$dir/${artifact##*/}.jar" "https://repo.maven.apache.org/maven2/$artifact.jar"
done
curl --parallel --parallel-max 4 --fail-early -fLsS --retry 1 --connect-timeout 8 --max-time 20 "$@"
java -cp "$dir/*" "$lab/Verify.java"
