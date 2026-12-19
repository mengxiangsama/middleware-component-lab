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
for mod in spring-jdbc spring-tx spring-beans spring-core spring-jcl; do
    curl -fLsS --retry 1 --max-time 35 "$base/org/springframework/$mod/6.2.19/$mod-6.2.19.jar" -o "$tmp/jars/$mod.jar"
done
curl -fLsS --retry 1 --max-time 35 "$base/com/mysql/mysql-connector-j/8.4.0/mysql-connector-j-8.4.0.jar" -o "$tmp/jars/mysql.jar"
(cd "$tmp/jars"; sha256sum -c <<'SUM'
d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5  mysql.jar
9994478bcea1423b8892d4eb0db942c94da0090167c3c684050c1eaef04491d0  spring-jcl.jar
52146689e71a911c92bac26677d73c692512a739893a57710cc233591756bff6  spring-core.jar
846dc8f30a639a36eb551ee99a30469be4d11bd285ca9daf164d98321571b404  spring-beans.jar
34a1b6f5d87ef4cca6849e1bc70a0f965eec6476737b3cae73ff2561a266ef73  spring-tx.jar
c81fd8aca952aac243d9327af12596c2058012c9d3784f1313477a6d2cc56306  spring-jdbc.jar
SUM
)
export PYTHONPATH="$driver"
python3 -B "$lab/launch.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$tmp/jars/*"
