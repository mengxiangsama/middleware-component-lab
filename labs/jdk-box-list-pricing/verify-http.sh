#!/bin/sh
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
java -m jdk.compiler/com.sun.tools.javac.Main -d "$tmp" \
    "$here/BoxListPricing.java" "$here/BoxPriceHttp.java"
java -cp "$tmp" BoxPriceHttp
