#!/bin/sh
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/jdk-shipment-upload.XXXXXXXX")
trap 'rmdir -- "$tmp"' EXIT
timeout 30 java --add-modules jdk.httpserver "$here/Verify.java" "$tmp"
