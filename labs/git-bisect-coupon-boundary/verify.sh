#!/bin/sh
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
scratch=$(mktemp -d "${TMPDIR:-/tmp}/coupon-bisect.XXXXXX")
trap 'rm -r -- "$scratch"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
export LC_ALL=C GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
git --version
cp "$here/check-boundary.sh" "$scratch/check-boundary.sh"

init() {
    git -c init.defaultBranch=main init -q "$1"
    cd "$1"
    git config user.name "Coupon Lab"
    git config user.email "coupon-lab@example.invalid"
    git config commit.gpgsign false
}

commit() {
    git add -A
    git commit -qm "$1"
    git rev-parse HEAD
}

rule() {
    printf 'def eligible(cents):\n    return cents %s 10000\n' "$1" > coupon.py
}

init "$scratch/exact"
rule '>='
good=$(commit "baseline: minimum spend includes 100.00")
printf 'release note\n' > notes.txt
commit "new merchant release notes" >/dev/null
rule '>'
regression=$(commit "regression: minimum spend excludes 100.00")
printf 'release note updated\n' >> notes.txt
bad=$(commit "update release note")
git bisect start "$bad" "$good" >/dev/null
git bisect run sh "$scratch/check-boundary.sh" > "$scratch/exact.log" 2>&1
grep -E "^$regression is the first .*bad.* commit$" "$scratch/exact.log"
test "$(git rev-parse refs/bisect/bad)" = "$regression"
git bisect reset >/dev/null 2>&1
test "$(git symbolic-ref --short HEAD)" = main
test -z "$(git status --porcelain)"

init "$scratch/ambiguous"
rule '>='
good=$(commit "baseline: minimum spend includes 100.00")
rm coupon.py
untestable=$(commit "migration: application entry unavailable")
rule '>'
bad=$(commit "migration ends: minimum spend excludes 100.00")
git bisect start "$bad" "$good" >/dev/null
set +e
git bisect run sh "$scratch/check-boundary.sh" > "$scratch/ambiguous.log" 2>&1
status=$?
set -e
test "$status" -ne 0
grep -E "first .*bad.* commit could be any of" "$scratch/ambiguous.log"
grep -F "$untestable" "$scratch/ambiguous.log" >/dev/null
grep -F "$bad" "$scratch/ambiguous.log" >/dev/null
if grep -E "is the first .*bad.* commit" "$scratch/ambiguous.log"; then exit 1; fi
echo "unavailable revision: two candidate commits, no unique result"
git bisect reset >/dev/null 2>&1
test "$(git symbolic-ref --short HEAD)" = main
test -z "$(git status --porcelain)"
