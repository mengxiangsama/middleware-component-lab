#!/bin/sh
set -eu
export LC_ALL=C GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
t=$(mktemp -d "${TMPDIR:-/tmp}/shell-git-eol.XXXXXX")
trap 'rm -rf -- "$t"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cd "$t"

git init -q -b main seed
git -C seed config user.name 'Lab Writer'
git -C seed config user.email 'lab@example.test'
printf '#!/bin/sh\nprintf "shipment_batch=7\\n"\n' >seed/report.sh
chmod +x seed/report.sh
git -C seed add report.sh
git -C seed commit -qm initial
git -C seed show HEAD:report.sh >blob.before
git clone -q --no-hardlinks -c core.autocrlf=true -- seed bad
git -C bad ls-files --eol report.sh
git -C bad ls-files --eol report.sh | grep -Eq 'i/lf[[:space:]]+w/crlf'
if (cd bad; ./report.sh) >bad.out 2>bad.err; then
    echo "expected CRLF script to fail direct Linux execution" >&2
    exit 1
fi

printf '%s\n' '*.sh text eol=lf' >seed/.gitattributes
git -C seed add .gitattributes
git -C seed commit -qm 'keep shell entry points LF'
git clone -q --no-hardlinks -c core.autocrlf=true -- seed good
git -C good ls-files --eol report.sh
git -C good ls-files --eol report.sh | grep -Eq 'i/lf[[:space:]]+w/lf'
git -C good show HEAD:report.sh >blob.after
cmp -s blob.before blob.after
test "$(cd good; ./report.sh)" = shipment_batch=7
printf 'indexed_bytes=UNCHANGED checkout_crlf=REJECTED checkout_lf=shipment_batch=7\n'
