#!/bin/sh
set -eu
case "${1-}" in
    "") ;;
    --recreate|--stale-edit) ;;
    *) exit 2 ;;
esac
test "$#" -le 1
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/zookeeper-order-watch.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
name=apache-zookeeper-3.9.7-bin
file=$name.tar.gz
url=https://downloads.apache.org/zookeeper/zookeeper-3.9.7

if [ -n "${ZOOKEEPER_ARCHIVE:-}" ]; then
    archive=$ZOOKEEPER_ARCHIVE
else
    archive="$tmp/$file"
    if ! curl -fLsS --proto "=https" --proto-redir "=https" --connect-timeout 10 --max-time 120 "$url/$file" -o "$archive"; then
        url=https://archive.apache.org/dist/zookeeper/zookeeper-3.9.7
        curl -fLsS --proto "=https" --proto-redir "=https" --connect-timeout 10 --max-time 120 "$url/$file" -o "$archive"
    fi
fi
# SHA-512 from the Apache 3.9.7 binary release, also enforced for local archives.
expected=69ce6bf0b6df9a9ecdf080bdc15758eef97ef176a88f1408214f2327fe6e5349fedf738031977e6fc2f52cb636b45779653389a6bfda75be9c82dd3e72f24f25
if command -v sha512sum >/dev/null 2>&1; then
    actual=$(sha512sum < "$archive")
else
    actual=$(shasum -a 512 < "$archive")
fi
test "${actual%% *}" = "$expected" || { echo 'ZooKeeper SHA-512 mismatch' >&2; exit 1; }
tar -xf "$archive" -C "$tmp"
lib="$tmp/$name/lib/*"
mkdir "$tmp/classes"
javac --release 21 -encoding UTF-8 -cp "$lib" -d "$tmp/classes" \
    "$here/Verify.java" "$here/LimitEditor.java" "$here/GuardedEdits.java"
java -Dzookeeper.admin.enableServer=false -Dlogback.configurationFile="$here/logback.xml" \
    --class-path "$tmp/classes:$lib" Verify "$tmp" "$@"
