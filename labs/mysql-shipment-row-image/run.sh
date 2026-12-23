#!/usr/bin/env bash
set -euo pipefail
test "$(id -u)" -ne 0
test "$(uname -sm)" = 'Linux x86_64'
: "${MYSQL_HOME_DIR:?set MySQL package directory}"
: "${LAB_DIR:?set a private lab directory}"
mysql="$MYSQL_HOME_DIR/bin/mysql"
mysqlbinlog="${MYSQL_BINLOG:-$MYSQL_HOME_DIR/bin/mysqlbinlog}"
test -x "$mysqlbinlog"
test -d "$LAB_DIR"
test -z "$(ls -A -- "$LAB_DIR")"
port=$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')
mkdir "$LAB_DIR/data"
"$MYSQL_HOME_DIR/bin/mysqld" --no-defaults --initialize-insecure --basedir="$MYSQL_HOME_DIR" --datadir="$LAB_DIR/data" >"$LAB_DIR/init.log" 2>&1
"$MYSQL_HOME_DIR/bin/mysqld" --no-defaults --basedir="$MYSQL_HOME_DIR" --datadir="$LAB_DIR/data" --socket='' --bind-address=127.0.0.1 --port="$port" --mysqlx=OFF --server-id=123 --log-bin=rows --binlog-format=ROW >"$LAB_DIR/server.log" 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null || :; wait "$pid" || :' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
sql() { "$mysql" --no-defaults --protocol=tcp -h127.0.0.1 -P"$port" -uroot --batch --skip-column-names "$@"; }
for i in {1..90}; do
  if sql -e 'SELECT 1' >/dev/null 2>&1; then break; fi
  kill -0 "$pid"
  sleep .2
done
sql -e 'SELECT VERSION()'
"$mysqlbinlog" --version
sql <<'SQL'
CREATE DATABASE lab_shipping;
USE lab_shipping;
CREATE TABLE shipment(id BIGINT PRIMARY KEY, status_code INT NOT NULL, tracking_no BIGINT NULL, rev INT NOT NULL) ENGINE=InnoDB;
INSERT INTO shipment VALUES (1,10,881234,1),(2,10,881234,1);
FLUSH BINARY LOGS;
SQL
for mode in MINIMAL FULL; do
  id=1; [[ "$mode" != FULL ]] || id=2
  file=$(sql -e 'SHOW MASTER STATUS' | cut -f1)
  sql lab_shipping <<SQL
SET SESSION binlog_row_image='$mode';
UPDATE shipment SET status_code=20, rev=2 WHERE id=$id;
UPDATE shipment SET tracking_no=NULL, rev=3 WHERE id=$id;
UPDATE shipment SET status_code=30, rev=4 WHERE id=$id;
BEGIN;
UPDATE shipment SET status_code=99, rev=5 WHERE id=$id;
ROLLBACK;
FLUSH BINARY LOGS;
SQL
  "$mysqlbinlog" --no-defaults --base64-output=DECODE-ROWS -vv "$LAB_DIR/data/$file" >"$LAB_DIR/$mode.txt"
done
sql -e 'SELECT id,status_code,tracking_no,rev FROM lab_shipping.shipment ORDER BY id' | tee "$LAB_DIR/latest.txt"
python3 -B "$(dirname "$0")/check.py" "$LAB_DIR"
