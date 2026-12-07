#!/bin/sh
set -eu

lab=$(CDPATH='' cd "$(dirname "$0")" && pwd)
temp=$(mktemp -d "${TMPDIR:-/tmp}/jackson-stock-quantity.XXXXXX")
cleanup() {
    rm -f -- "$temp"/jackson-core.jar "$temp"/jackson-databind.jar "$temp"/jackson-annotations.jar
    rmdir -- "$temp"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

central=https://repo.maven.apache.org/maven2
download() {
    curl -fLsS --retry 1 --connect-timeout 8 --max-time 20 "$central/$1" -o "$temp/$2"
}

download tools/jackson/core/jackson-core/3.3.0/jackson-core-3.3.0.jar jackson-core.jar
download tools/jackson/core/jackson-databind/3.3.0/jackson-databind-3.3.0.jar jackson-databind.jar
download com/fasterxml/jackson/core/jackson-annotations/2.23/jackson-annotations-2.23.jar jackson-annotations.jar
java --class-path "$temp/*" "$lab/Verify.java"
