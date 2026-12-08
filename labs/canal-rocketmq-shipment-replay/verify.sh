#!/bin/sh
set -eu
test "$#" -eq 0
test "$(id -u)" -ne 0
test "$(uname -m)" = x86_64
test "$(uname -s)" = Linux
interfaces=$(awk -F: 'NR>2 { gsub(/[[:space:]]/,"",$1); print $1 }' /proc/net/dev)
if [ "$interfaces" != lo ]; then
    echo "Use an isolated Linux network namespace with only loopback; no Broker was started." >&2
    exit 2
fi
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/canal-rocketmq-replay.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
dist=rocketmq-all-5.3.4-bin-release
if [ -n "${LAB_ROCKETMQ_HOME:-}" ]; then
    mq=$LAB_ROCKETMQ_HOME
else
    zip=$tmp/$dist.zip
    curl -fLsS --connect-timeout 8 --max-time 45 \
      "https://downloads.apache.org/rocketmq/5.3.4/$dist.zip" -o "$zip" ||
    curl -fLsS --connect-timeout 8 --max-time 70 \
      "https://mirrors.ibiblio.org/pub/mirrors/apache/rocketmq/5.3.4/$dist.zip" -o "$zip"
    printf '%s  %s\n' 88508d5480421ce1582e56aa2e3b6e28ea6b88418cf618fd79a78f996a7ae853ee1ea98780377235ed396ce2bc82b4f3d88a838c72076760466702d881bfc6ae "$zip" |
      sha512sum -c -
    unzip -q "$zip" -d "$tmp"
    mq=$tmp/$dist
fi
test -r "$mq/lib/rocketmq-broker-5.3.4.jar"
if [ -n "${LAB_CANAL_REPLAY_DEPS:-}" ]; then
    deps=$LAB_CANAL_REPLAY_DEPS
else
    deps=$tmp/deps
    mkdir "$deps"
fi
while read -r hash artifact; do
    name=${artifact##*/}.jar
    if [ -z "${LAB_CANAL_REPLAY_DEPS:-}" ]; then
        curl -fLsS --connect-timeout 8 --max-time 25 "https://repo.maven.apache.org/maven2/$artifact.jar" -o "$deps/$name" ||
        curl -fLsS --connect-timeout 8 --max-time 25 "https://repo1.maven.org/maven2/$artifact.jar" -o "$deps/$name"
    fi
    printf '%s  %s\n' "$hash" "$deps/$name" | sha256sum -c -
done <"$lab/maven-artifacts.txt"
python3 -B "$lab/run.py" "$mq" "$deps" "$tmp/work"
