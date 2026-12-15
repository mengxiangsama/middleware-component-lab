#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/ch-visit-22.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
case "${1:-}" in
    "") checker=verify_server.py ;;
    --function-scope) checker=verify_function_scope.py ;;
    --revision) checker=verify_revision.py ;;
    --uv-state) checker=verify_uv_state.py ;;
    --screen-depth) checker=verify_screen_depth.py ;;
    *) echo "Usage: $0 [--function-scope | --revision | --uv-state | --screen-depth]" >&2; exit 2 ;;
esac
. "$here/server-env.sh"
python3 -B "$here/$checker" "$ch22" "$tmp/instance"
