#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
case "$#:${1:-}" in
  0:|1:--threshold|1:--inbox) ;;
  *) echo 'usage: verify.sh [--threshold|--inbox]' >&2; exit 2 ;;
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
if [ "${1:-}" = "--inbox" ]; then
  test "$(id -u)" != 0 || { echo 'PostgreSQL needs a non-root user' >&2; exit 2; }
  case "$(uname -s):$(uname -m)" in
    Darwin:arm64)
      arch=darwin-arm64v8
      pgsha=19022eadefcbb09274519e88daa3cf3f5888d5fdd96beaf63922285970e6adc3 ;;
    Linux:x86_64)
      arch=linux-amd64
      pgsha=5a57b56942ed55dcbbec750d22369655e64f9c1c92f40a7e0ff1c66597271810 ;;
    *) echo 'Requires macOS arm64 or Linux x86_64' >&2; exit 2 ;;
  esac
  central=https://repo.maven.apache.org/maven2
  binary=embedded-postgres-binaries-$arch
  if [ -n "${LAB_PG_JAR:-}" ]; then
    cp "$LAB_PG_JAR" "$tmp/pg.jar"
  else
    curl -qfsSL --connect-timeout 10 --max-time 90 \
      "$central/io/zonky/test/postgres/$binary/17.8.0/$binary-17.8.0.jar" -o "$tmp/pg.jar"
  fi
  if [ -n "${LAB_JDBC_JAR:-}" ]; then
    cp "$LAB_JDBC_JAR" "$tmp/jdbc.jar"
  else
    curl -qfsSL --connect-timeout 10 --max-time 40 \
      "$central/org/postgresql/postgresql/42.7.14/postgresql-42.7.14.jar" -o "$tmp/jdbc.jar"
  fi
  (
    cd "$tmp"
    printf '%s  pg.jar\n%s  jdbc.jar\n' "$pgsha" \
      73914527305a40cce504b0d3d90b23caf565136912d607ae8ae7c5895512332c > checksums
    if command -v sha256sum >/dev/null 2>&1; then
      sha256sum -c checksums
    else
      shasum -a 256 -c checksums
    fi
    unzip -q pg.jar '*.txz'
    mkdir server
    tar -xJf ./*.txz -C server
  )
  cp "$here/inbox.sql" "$tmp/"
  full=$(CDPATH= cd -- "$tmp" && pwd)
  cp_path="$full:$full/hdr.jar:$full/jdbc.jar"
  javac -cp "$cp_path" -d "$tmp" "$here/ShipmentInbox.java" "$here/VerifyInbox.java"
  python3 -B "$here/run_inbox.py" "$tmp" "$cp_path"
fi
