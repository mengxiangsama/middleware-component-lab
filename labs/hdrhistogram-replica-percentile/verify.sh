#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
case "$#:${1:-}" in
  0:|1:--threshold) ;;
  *) echo 'usage: verify.sh [--threshold]' >&2; exit 2 ;;
esac
tmp=$(mktemp -d "${TMPDIR:-/tmp}/hdr-replica-merge.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
url=https://repo.maven.apache.org/maven2/org/hdrhistogram/HdrHistogram/2.2.1/HdrHistogram-2.2.1.jar
if [ -n "${LAB_HDR_JAR:-}" ]; then
  cp "$LAB_HDR_JAR" "$tmp/hdr.jar"
else
  curl -q --retry 1 -fLsS --max-time 25 "$url" -o "$tmp/hdr.jar"
fi
(
  cd "$tmp"
  hash=df6afd38afcf79fc5c8e67087ea953c1b83b040176d5f573db4ce91a260fc07c
  if command -v sha256sum >/dev/null 2>&1; then
    printf '%s  hdr.jar\n' "$hash" | sha256sum -c -
  else
    printf '%s  hdr.jar\n' "$hash" | shasum -a 256 -c -
  fi
)
if [ "$#" = 0 ]; then
  java -cp "$tmp/hdr.jar" "$here/Verify.java"
else
  javac -cp "$tmp/hdr.jar" -d "$tmp" "$here/Verify.java" "$here/ShipmentWindow.java" "$here/VerifyThreshold.java"
  java -cp "$tmp:$tmp/hdr.jar" Verify
  java -cp "$tmp:$tmp/hdr.jar" VerifyThreshold
fi
