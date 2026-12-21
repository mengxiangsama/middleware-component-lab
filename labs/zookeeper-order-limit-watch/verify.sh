#!/bin/sh
set -eu
case "${1-}" in
    "") ;;
    --recreate) ;;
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
if ! curl -fLsS --max-time 40 "$url/$file" -o "$tmp/$file"; then
    url=https://archive.apache.org/dist/zookeeper/zookeeper-3.9.7
    curl -fLsS --max-time 40 "$url/$file" -o "$tmp/$file"
fi
curl -fLsS --max-time 20 "$url/$file.sha512" -o "$tmp/checksum"
hash=$(awk '{for(i=1;i<=NF;i++) if(length($i)==128 && $i ~ /^[0-9A-Fa-f]+$/) {print tolower($i); exit}}' "$tmp/checksum")
test -n "$hash"
(cd "$tmp"; printf '%s  %s\n' "$hash" "$file" | sha512sum -c -; tar -xf "$file")
java -Dzookeeper.admin.enableServer=false -Dlogback.configurationFile="$here/logback.xml" \
    --class-path "$tmp/$name/lib/*" "$here/Verify.java" "$tmp" "$@"
