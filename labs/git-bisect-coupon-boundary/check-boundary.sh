#!/bin/sh
# Keep this regression probe outside the worktree being bisected.
set -u
test -f coupon.py || exit 125
command -v python3 >/dev/null || exit 125
python3 -B - <<'PY'
import sys

try:
    from coupon import eligible
except (ImportError, SyntaxError) as e:
    print(f"Cannot test this revision: {e}", file=sys.stderr)
    sys.exit(125)

try:
    actual = tuple(eligible(cents) for cents in (9999, 10000, 10001))
except Exception as e:
    print(f"Cannot evaluate this revision: {e}", file=sys.stderr)
    sys.exit(125)
expected = (False, True, True)
if actual != expected:
    print(f"coupon boundary regression: {actual!r}", file=sys.stderr)
    sys.exit(1)
PY
