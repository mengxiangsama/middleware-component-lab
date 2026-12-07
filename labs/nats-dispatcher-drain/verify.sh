#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
: "${NATS_SERVER:?set NATS_SERVER to the nats-server executable}"
: "${JNATS_JAR:?set JNATS_JAR to the jnats 2.27.0 jar}"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/nats-dispatcher-drain.XXXXXXXX")
pid=
cleanup() {
    if [ -n "$pid" ]; then
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
    fi
    rm -rf -- "$tmp"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
"$NATS_SERVER" -a 127.0.0.1 -p -1 --ports_file_dir "$tmp" >"$tmp/broker.log" 2>&1 &
pid=$!
p="$tmp/${NATS_SERVER##*/}_$pid.ports"
n=0
until [ -s "$p" ]; do
    n=$((n+1))
    if [ "$n" -ge 40 ] || ! kill -0 "$pid" 2>/dev/null; then
        cat "$tmp/broker.log" >&2
        exit 1
    fi
    sleep 0.1
done
url=$(python3 - "$p" <<'PY'
import json
import sys
from pathlib import Path
with Path(sys.argv[1]).open() as f:
    print(json.load(f)["nats"][0])
PY
)
java -cp "$JNATS_JAR" "$here/Verify.java" "$url"
