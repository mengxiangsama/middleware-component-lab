#!/bin/sh
set -eu
test "$#" -le 1
mode=${1:-}
case "$mode" in
    ""|--source|--source-restart|--source-empty-meta|--source-retained-meta|--source-restore-meta|--source-guarded-meta|--source-unflushed|--source-routing|--source-routing-broad|--source-signup-coupons|--source-row-image-flat|--source-row-image-binary) ;;
    *) echo 'usage: verify.sh [--source|--source-restart|--source-empty-meta|--source-retained-meta|--source-restore-meta|--source-guarded-meta|--source-unflushed|--source-routing|--source-routing-broad|--source-signup-coupons|--source-row-image-flat|--source-row-image-binary]' >&2; exit 2 ;;
esac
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
if [ -n "$mode" ]; then
    here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
    . "$here/mysql-env.sh"
    if [ -n "${LAB_CANAL_DEPLOYER_ARCHIVE:-}" ]; then
        archive=$LAB_CANAL_DEPLOYER_ARCHIVE
    else
        archive=$tmp/canal.deployer-1.1.8.tar.gz
        curl -fLsS --connect-timeout 10 --max-time 105 \
          https://github.com/alibaba/canal/releases/download/canal-1.1.8/canal.deployer-1.1.8.tar.gz -o "$archive"
    fi
    printf '%s  %s\n' 9322af29323eaca78e0085e245d8ef9697908feda01d9352532f9ca0c8b44cc7 "$archive" | sha256sum -c -
    mkdir "$tmp/canal"
    tar -xzf "$archive" -C "$tmp/canal"
    if [ "$mode" = --source-signup-coupons ]; then
        name=mysql-connector-j-8.4.0.jar
        jar=$tmp/jdbc/$name
        mkdir "$tmp/jdbc"
        curl -fLsS --connect-timeout 8 --max-time 30 \
            "https://repo.maven.apache.org/maven2/com/mysql/mysql-connector-j/8.4.0/$name" -o "$jar"
        printf '%s  %s\n' d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5 "$jar" | sha256sum -c -
        export LAB_COUPON_JAR="$jar"
    fi
    PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/source_run.py" \
        "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$mq" "$deps" "$tmp/canal" "$tmp/work" "$mode"
else
    python3 -B "$lab/run.py" "$mq" "$deps" "$tmp/work"
fi
