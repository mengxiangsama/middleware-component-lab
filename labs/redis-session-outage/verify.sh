#!/bin/sh
set -eu
LAB=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
RUN=$(mktemp -d "${TMPDIR:-/tmp}/mcl-session-outage.XXXXXX")
trap 'rm -rf "$RUN"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
runner=verify.py
if [ "${1:-}" = --touch ]; then
    runner=verify_touch.py
    shift
fi
python3 -m venv "$RUN/venv"
"$RUN/venv/bin/python" -m pip --disable-pip-version-check --no-cache-dir install 'redis==5.2.1'
if [ "$#" -eq 2 ] && [ "$1" = --redis-server ]; then
    REDIS=$2
elif [ "$#" -eq 0 ]; then
    curl --fail --location --retry 2 --connect-timeout 10 --max-time 120 \
      https://download.redis.io/releases/redis-7.4.2.tar.gz -o "$RUN/redis.tar.gz"
    python3 - "$RUN/redis.tar.gz" <<'PY'
import hashlib
from pathlib import Path
import sys
expected = "4ddebbf09061cbb589011786febdb34f29767dd7f89dbe712d2b68e808af6a1f"
actual = hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest()
if actual != expected:
    raise SystemExit("Redis 7.4.2 archive SHA256 mismatch")
print("Redis 7.4.2 archive SHA256 verified")
PY
    tar -xzf "$RUN/redis.tar.gz" -C "$RUN"
    make -C "$RUN/redis-7.4.2" -j2 MALLOC=libc BUILD_TLS=no redis-server >"$RUN/build.log" 2>&1 || {
      tail -60 "$RUN/build.log"; exit 1;
    }
    REDIS="$RUN/redis-7.4.2/src/redis-server"
else
    echo 'usage: verify.sh [--touch] [--redis-server /absolute/path/to/redis-server]' >&2
    exit 2
fi
PYTHONDONTWRITEBYTECODE=1 "$RUN/venv/bin/python" "$LAB/$runner" --redis-server "$REDIS"
echo 'CLEANUP: verification wrapper removes its venv, downloaded archive, source and build outputs'
