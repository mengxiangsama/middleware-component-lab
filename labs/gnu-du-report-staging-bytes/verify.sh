#!/bin/sh
set -eu
export LC_ALL=C
t=$(mktemp -d "${TMPDIR:-/tmp}/report-bytes.XXXXXX")
trap 'rm -rf -- "$t"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cd "$t"
n=8388608

# Same logical contents, different allocation on the tested filesystem.
truncate -s "$n" sparse.report
printf 'END\n' | dd of=sparse.report bs=1 seek="$((n-4))" conv=notrunc status=none
cp --reflink=never --sparse=never sparse.report dense.report
cmp -s sparse.report dense.report
bytes() { du -B1 "$@" | awk 'END {print $1}'; }
sparse=$(bytes sparse.report)
dense=$(bytes dense.report)
test "$(bytes --apparent-size sparse.report)" -eq "$n"
test "$(bytes --apparent-size dense.report)" -eq "$n"
test "$sparse" -lt "$dense"

# Two paths are not necessarily two allocations.
ln dense.report retained.report
test "$(stat -c %i dense.report)" = "$(stat -c %i retained.report)"
test "$(stat -c %h retained.report)" -eq 2
test "$(bytes -c dense.report retained.report)" -eq "$dense"
test "$(bytes -cl dense.report retained.report)" -eq "$((dense*2))"
rm -- dense.report
test "$(stat -c %h retained.report)" -eq 1
test "$(bytes retained.report)" -eq "$dense"

printf 'logical_each=%s sparse_allocated=%s dense_allocated=%s\n' "$n" "$sparse" "$dense"
printf 'two_names_deduplicated=%s count_links=%s remaining_after_unlink=%s\n' "$dense" "$((dense*2))" "$(bytes retained.report)"
