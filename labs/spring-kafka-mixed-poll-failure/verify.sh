#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/spring-kafka-west.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
mkdir "$tmp/deps"
archive=kafka_2.13-4.4.0.tgz
url=https://downloads.apache.org/kafka/4.4.0
if ! curl -fLsS --max-time 75 "$url/$archive" -o "$tmp/$archive"; then
    url=https://archive.apache.org/dist/kafka/4.4.0
    curl -fLsS --max-time 75 "$url/$archive" -o "$tmp/$archive"
fi
curl -fLsS --max-time 20 "$url/$archive.sha512" -o "$tmp/checksum"
hash=$(python3 - "$tmp/checksum" "$archive" <<'PYHASH'
import re
import sys
from pathlib import Path
name, groups = Path(sys.argv[1]).read_text(encoding="ascii").split(":", 1)
checksum = "".join(groups.split()).lower()
if name.strip() != sys.argv[2] or not re.fullmatch(r"[0-9a-f]{128}", checksum):
    raise SystemExit("invalid Apache checksum format")
print(checksum)
PYHASH
)
(cd "$tmp"; printf '%s  %s\n' "$hash" "$archive" | sha512sum -c -; tar -xf "$archive")
base=https://repo.maven.apache.org/maven2
set --
for gav in \
    org/springframework/kafka/spring-kafka/4.2.0 \
    org/springframework/spring-core/7.1.0 \
    org/springframework/spring-beans/7.1.0 \
    org/springframework/spring-context/7.1.0 \
    org/springframework/spring-expression/7.1.0 \
    org/springframework/spring-aop/7.1.0 \
    org/springframework/spring-messaging/7.1.0 \
    org/springframework/spring-tx/7.1.0 \
    commons-logging/commons-logging/1.3.6 \
    io/micrometer/micrometer-observation/1.18.0 \
    io/micrometer/micrometer-commons/1.18.0
do
    v=${gav##*/}; n=${gav%/*}; n=${n##*/}
    set -- "$@" -o "$tmp/deps/$n.jar" "$base/$gav/$n-$v.jar"
done
curl --parallel --parallel-max 5 --fail-early -fLsS --connect-timeout 8 --max-time 25 "$@"
TMPDIR="$tmp" python3 -B "$here/verify.py" "$tmp/kafka_2.13-4.4.0" "$tmp/deps"
