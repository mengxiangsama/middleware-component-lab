#!/bin/sh
set -eu
test "$#" -le 1
case "${1:-}" in
    "") program=run_lab.py ;;
    --redeem) program=redeem_lab.py ;;
    --promotion) program=promotion_lab.py ;;
    --promotion-tiers) program=promotion_tiers_lab.py ;;
    --promotion-tier-checkout) program=promotion_tier_checkout_lab.py ;;
    --promotion-checkout) program=promotion_checkout_lab.py ;;
    --promotion-bundle) program=promotion_bundle_lab.py ;;
    --coupon-lists) program=coupon_lists_lab.py ;;
    --coupon-expiry) program=expiry_lab.py ;;
    --scope-concat) program=scope_concat_lab.py ;;
    --json-scope-index) program=json_scope_index.py ;;
    *) printf 'usage: %s [--redeem|--promotion|--promotion-tiers|--promotion-tier-checkout|--promotion-checkout|--promotion-bundle|--coupon-lists|--coupon-expiry|--scope-concat|--json-scope-index]\n' "$0" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -m)" = x86_64
test "$(uname -s)" = Linux
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-coupon-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$program" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
