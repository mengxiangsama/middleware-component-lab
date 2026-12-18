#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here="$lab/../mysql-commission-settlement"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM
export TMPDIR="$tmp" PYTHONNOUSERSITE=1
. "$here/mysql-env.sh"
mkdir "$tmp/jars"
base=https://repo.maven.apache.org/maven2
for mod in spring-context spring-core spring-jcl; do
    curl -fLsS --retry 1 --max-time 35 "$base/org/springframework/$mod/5.3.31/$mod-5.3.31.jar" \
        -o "$tmp/jars/$mod-5.3.31.jar"
done
curl -fLsS --retry 1 --max-time 35 "$base/com/mysql/mysql-connector-j/8.4.0/mysql-connector-j-8.4.0.jar" \
    -o "$tmp/jars/mysql-connector-j-8.4.0.jar"
(cd "$tmp/jars"; sha256sum -c <<'SUM'
38def055d1e22b5514b1cb19cef4474e5c1b0d2127c483e7d014bde87c4a4cf3  spring-context-5.3.31.jar
7013ed3da15a8d4be797f5c310f9aa1b196b97f2313bc41e60ef3f5627224fe9  spring-core-5.3.31.jar
eee0df6a25a9c56d228ea86272546aa5a0656caf2f14e7b375417b066abbc0db  spring-jcl-5.3.31.jar
d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5  mysql-connector-j-8.4.0.jar
SUM
)
export PYTHONPATH="$driver"
python3 -B "$lab/verify.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$tmp/jars/*"
