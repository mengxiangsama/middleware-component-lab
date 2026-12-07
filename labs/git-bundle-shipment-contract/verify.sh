#!/bin/sh
set -eu
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null LC_ALL=C
work=$(mktemp -d "${TMPDIR:-/tmp}/shipment-bundle.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
source="$work/source"
dest="$work/offline"
git init -q -b release "$source"
git -C "$source" config user.name 'Synthetic Lab'
git -C "$source" config user.email lab@example.invalid
mkdir "$source/contracts"
printf '%s\n' '{"revision":1,"required":["tracking"]}' > "$source/contracts/scan.json"
git -C "$source" add contracts/scan.json
git -C "$source" commit -qm base
base=$(git -C "$source" rev-parse HEAD)
git -C "$source" bundle create "$work/base.bundle" refs/heads/release

printf '%s\n' '{"revision":2,"required":["tracking","warehouse"]}' > "$source/contracts/scan.json"
git -C "$source" commit -qam approved
approved=$(git -C "$source" rev-parse HEAD)
# The lab obtains this independently from the authoring checkout, not list-heads.
sha256sum "$source/contracts/scan.json" | cut -d ' ' -f 1 > "$work/approved.sha"
git -C "$source" bundle create "$work/delta.bundle" "$base"..refs/heads/release

git init -q -b offline-seed "$dest"
# A listed release head is not proof that its predecessor exists locally.
test "$(git -C "$dest" bundle list-heads "$work/delta.bundle")" = "$approved refs/heads/release"
if git -C "$dest" bundle verify "$work/delta.bundle" > "$work/rejection.log" 2>&1; then
  printf '%s\n' 'unexpectedly accepted missing prerequisite' >&2
  exit 1
fi
grep -F "$base" "$work/rejection.log" >/dev/null
if git -C "$dest" show-ref --verify --quiet refs/heads/release; then exit 1; fi
printf '%s\n' 'delta lists the approved head but cannot be applied to an empty repository'

git -C "$dest" bundle verify "$work/base.bundle" >/dev/null
git -C "$dest" fetch -q --no-tags "$work/base.bundle" refs/heads/release:refs/heads/release
git -C "$dest" checkout -q release
test "$(git -C "$dest" rev-parse HEAD)" = "$base"
grep -F '"revision":1' "$dest/contracts/scan.json" >/dev/null
git -C "$dest" bundle verify "$work/delta.bundle" >/dev/null
git -C "$dest" fetch -q --no-tags "$work/delta.bundle" refs/heads/release:refs/heads/incoming
test "$(git -C "$dest" rev-parse release)" = "$base"
test "$(git -C "$dest" rev-parse incoming)" = "$approved"
git -C "$dest" merge-base --is-ancestor release incoming
actual=$(git -C "$dest" show incoming:contracts/scan.json | sha256sum | cut -d ' ' -f 1)
test "$actual" = "$(cat "$work/approved.sha")"
git -C "$dest" merge -q --ff-only incoming
test "$(git -C "$dest" rev-parse HEAD)" = "$approved"
test "$(cat "$dest/contracts/scan.json")" = '{"revision":2,"required":["tracking","warehouse"]}'
printf '%s\n' 'base seeded revision 1; verified delta advanced to revision 2, warehouse required'
git --version
