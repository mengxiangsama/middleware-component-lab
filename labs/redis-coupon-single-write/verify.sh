#!/bin/sh
set -eu
here=$(CDPATH='' cd "$(dirname "$0")" && pwd)
server=${REDIS_SERVER:-redis-server}
cli=${REDIS_CLI:-redis-cli}
server=$(command -v "$server")
cli=$(command -v "$cli")
"$server" --version
python3 -B "$here/check.py" "$server" "$cli"
