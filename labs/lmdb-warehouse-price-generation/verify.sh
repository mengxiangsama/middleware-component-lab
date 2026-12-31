#!/bin/sh
set -eu
[ "$#" -eq 1 ] || { echo "usage: $0 /path/to/lmdb" >&2; exit 2; }
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
lib=$(CDPATH='' cd -- "$1/libraries/liblmdb" && pwd)
test -f "$lib/lmdb.h"
scratch=$(mktemp -d "${TMPDIR:-/tmp}/lmdb-warehouse-price.XXXXXX")
trap 'rm -r -- "$scratch"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
mkdir "$scratch/db"
cc -O2 -pthread -I"$lib" "$here/verify.c" "$lib/mdb.c" "$lib/midl.c" -o "$scratch/verify"
"$scratch/verify" "$scratch/db"

mkdir "$scratch/release" "$scratch/backup"
cc -O2 -pthread -I"$lib" "$here/verify_release.c" "$lib/mdb.c" "$lib/midl.c" -o "$scratch/release-test"
"$scratch/release-test" "$scratch/release" "$scratch/backup"

mkdir "$scratch/capacity"
cc -O2 -pthread -I"$lib" "$here/verify_capacity.c" "$lib/mdb.c" "$lib/midl.c" -o "$scratch/capacity-test"
"$scratch/capacity-test" "$scratch/capacity"

mkdir "$scratch/resize"
cc -O2 -pthread -I"$lib" "$here/verify_resize.c" "$lib/mdb.c" "$lib/midl.c" -o "$scratch/resize-test"
"$scratch/resize-test" "$scratch/resize"
