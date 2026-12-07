#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/kafka-open-transaction.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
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
TMPDIR="$tmp" python3 -B "$here/verify.py" "$tmp/kafka_2.13-4.4.0"
