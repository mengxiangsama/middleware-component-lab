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
for dep in com/zaxxer/HikariCP/7.1.0/HikariCP-7.1.0 \
    org/slf4j/slf4j-api/2.0.17/slf4j-api-2.0.17 org/slf4j/slf4j-nop/2.0.17/slf4j-nop-2.0.17 \
    com/mysql/mysql-connector-j/8.4.0/mysql-connector-j-8.4.0; do
    curl -fLsS --retry 1 --max-time 35 "$base/$dep.jar" -o "$tmp/jars/${dep##*/}.jar"
done
(cd "$tmp/jars"; sha256sum -c <<'SUM'
2be45c641b841e81df87292e181f2c203500c5f0e9a1676f135927387f3cf40b  HikariCP-7.1.0.jar
d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5  mysql-connector-j-8.4.0.jar
7b751d952061954d5abfed7181c1f645d336091b679891591d63329c622eb832  slf4j-api-2.0.17.jar
3716f83649ec66161a2edefd4f49df34d1dd1c51cdcf941996c6987260f0a829  slf4j-nop-2.0.17.jar
SUM
)
export PYTHONPATH="$driver"
python3 -B "$lab/verify.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$tmp/jars/*"
