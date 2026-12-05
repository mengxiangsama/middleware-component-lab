#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/rocketmq-body-filter.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
name=rocketmq-all-5.5.1-bin-release
archive=$name.zip
url=https://downloads.apache.org/rocketmq/5.5.1
if ! curl -fLsS --connect-timeout 10 --max-time 70 "$url/$archive" -o "$tmp/$archive"; then
    url=https://archive.apache.org/dist/rocketmq/5.5.1
    curl -fLsS --connect-timeout 10 --max-time 70 "$url/$archive" -o "$tmp/$archive"
fi
curl -fLsS --max-time 20 "$url/$archive.sha512" -o "$tmp/checksum"
hash=$(python3 - "$tmp/checksum" "$archive" <<'PYHASH'
import re
import sys
from pathlib import Path
text=Path(sys.argv[1]).read_text(encoding="ascii").strip()
match=re.search(r"\b[0-9a-fA-F]{128}\b",text)
if match:
    print(match[0].lower())
else:
    name, groups=text.split(":",1)
    checksum="".join(groups.split()).lower()
    if name.strip()!=sys.argv[2] or not re.fullmatch(r"[0-9a-f]{128}",checksum):
        raise SystemExit("invalid release SHA-512")
    print(checksum)
PYHASH
)
(cd "$tmp"; printf '%s  %s\n' "$hash" "$archive" | sha512sum -c -; unzip -q "$archive")
TMPDIR="$tmp" python3 -B "$here/verify.py" "$tmp/$name"
