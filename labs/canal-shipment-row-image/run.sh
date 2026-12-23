#!/usr/bin/env bash
set -euo pipefail
test "$(id -u)" -ne 0
test "$(uname -sm)" = 'Linux x86_64'
test "$(awk -F: 'NR>2 {gsub(/[[:space:]]/,"",$1); print $1}' /proc/net/dev)" = lo
: "${MYSQL_HOME_DIR:?}"
: "${CANAL_DIST:?}"
: "${CANAL_CLIENT_JAR:?}"
: "${LAB_DIR:?}"
test -d "$LAB_DIR"
test -z "$(ls -A -- "$LAB_DIR")"
here=$(cd "$(dirname "$0")" && pwd)
mysql="$MYSQL_HOME_DIR/bin/mysql"
"$MYSQL_HOME_DIR/bin/mysqld" --version | grep -F '8.0.46'
read -r mysql_port canal_port admin_port metrics_port < <(python3 - <<'PY'
import socket
with socket.socket() as first, socket.socket() as second, socket.socket() as third, socket.socket() as fourth:
    ports = [first, second, third, fourth]
    for s in ports:
        s.bind(("127.0.0.1", 0))
    print(*(s.getsockname()[1] for s in ports))
PY
)
db_pid= canal_pid=
cleanup() {
    for proc in "$canal_pid" "$db_pid"; do
        if [[ -n "$proc" ]]; then kill "$proc" 2>/dev/null || :; wait "$proc" || :; fi
    done
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
export TMPDIR="$LAB_DIR" HOME="$LAB_DIR"
cd "$LAB_DIR"
mkdir data pos
cp -a "$CANAL_DIST/conf" conf
"$MYSQL_HOME_DIR/bin/mysqld" --no-defaults --initialize-insecure --basedir="$MYSQL_HOME_DIR" --datadir="$LAB_DIR/data" >init.log 2>&1
"$MYSQL_HOME_DIR/bin/mysqld" --no-defaults --basedir="$MYSQL_HOME_DIR" --datadir="$LAB_DIR/data" --socket='' --bind-address=127.0.0.1 --port="$mysql_port" --mysqlx=OFF --server-id=123 --log-bin=rows --binlog-format=ROW >mysql.log 2>&1 &
db_pid=$!
sql() { "$mysql" --no-defaults --protocol=tcp -h127.0.0.1 -P"$mysql_port" -uroot --batch --skip-column-names "$@"; }
for i in {1..90}; do
    if sql -e 'SELECT 1' >/dev/null 2>&1; then break; fi
    kill -0 "$db_pid"; sleep .2
done
secret=$(python3 -c 'import secrets;print(secrets.token_hex(12))')
sql <<SQL
CREATE DATABASE lab_shipping;
USE lab_shipping;
CREATE TABLE shipment(id BIGINT PRIMARY KEY,status_code INT NOT NULL,tracking_no BIGINT NULL,rev INT NOT NULL) ENGINE=InnoDB;
INSERT INTO shipment VALUES (1,10,881234,1),(2,10,881234,1);
CREATE USER 'canal_lab'@'localhost' IDENTIFIED WITH mysql_native_password BY '$secret';
GRANT REPLICATION SLAVE,REPLICATION CLIENT ON *.* TO 'canal_lab'@'localhost';
GRANT SELECT ON lab_shipping.shipment TO 'canal_lab'@'localhost';
SQL
read -r journal coord _ < <(sql -e 'SHOW MASTER STATUS')
export LAB_SECRET="$secret"
python3 - "$LAB_DIR" "$canal_port" "$admin_port" "$metrics_port" "$mysql_port" "$journal" "$coord" <<'PY'
import os,sys
from pathlib import Path
work,port,admin,metrics,db,journal,coord = sys.argv[1:]
def rewrite(path, updates):
    p = Path(path)
    keep = [line for line in p.read_text().splitlines() if line.split("=",1)[0].strip() not in updates]
    p.write_text("\n".join(keep + [f"{k}={v}" for k,v in updates.items()]) + "\n")
rewrite("conf/canal.properties", {
    "canal.ip": "127.0.0.1", "canal.port": port, "canal.admin.port": admin,
    "canal.metrics.pull.port": metrics, "canal.serverMode": "tcp",
    "canal.withoutNetty": "false", "canal.conf.dir": f"{work}/conf",
    "canal.file.data.dir": f"{work}/pos", "canal.auto.scan": "false",
    "canal.destinations": "example", "canal.instance.parser.parallel": "false",
})
rewrite("conf/example/instance.properties", {
    "canal.instance.mysql.slaveId": "47", "canal.instance.master.address": f"127.0.0.1:{db}",
    "canal.instance.master.journal.name": journal, "canal.instance.master.position": coord,
    "canal.instance.gtidon": "false", "canal.instance.tsdb.enable": "false",
    "canal.instance.dbUsername": "canal_lab", "canal.instance.dbPassword": os.environ["LAB_SECRET"],
    "canal.instance.filter.regex": "lab_shipping[.]shipment",
})
PY
unset LAB_SECRET secret
export canal_logpath="$LAB_DIR/canal-logs"
java -Xmx384m -XX:ActiveProcessorCount=2 -Duser.home="$LAB_DIR" -Djava.net.preferIPv4Stack=true \
    -DappName=otter-canal -Dlogback.configurationFile="$LAB_DIR/conf/logback.xml" \
    -Dcanal.conf="$LAB_DIR/conf/canal.properties" -cp "$LAB_DIR/conf:$CANAL_DIST/lib/*" \
    com.alibaba.otter.canal.deployer.CanalLauncher >canal.log 2>&1 &
canal_pid=$!
for i in {1..90}; do
    if python3 -c 'import socket,sys;s=socket.create_connection(("127.0.0.1",int(sys.argv[1])),.2);s.close()' "$canal_port" 2>/dev/null; then break; fi
    kill -0 "$canal_pid"; sleep .2
done
for mode in MINIMAL FULL; do
    id=1; [[ "$mode" != FULL ]] || id=2
    sql lab_shipping <<SQL
SET SESSION binlog_row_image='$mode';
UPDATE shipment SET status_code=20, rev=2 WHERE id=$id;
UPDATE shipment SET tracking_no=NULL, rev=3 WHERE id=$id;
UPDATE shipment SET status_code=30, rev=4 WHERE id=$id;
START TRANSACTION;
UPDATE shipment SET status_code=99, rev=5 WHERE id=$id;
ROLLBACK;
SQL
done
actual=$(sql -e 'SELECT id,status_code,tracking_no,rev FROM lab_shipping.shipment ORDER BY id')
printf '%s\n' "$actual"
test "$actual" = $'1\t30\tNULL\t4\n2\t30\tNULL\t4'
timeout 55 java -XX:ActiveProcessorCount=2 -Duser.home="$LAB_DIR" -cp "$CANAL_CLIENT_JAR:$CANAL_DIST/lib/*" \
    "$here/InspectShipment.java" "$canal_port"
