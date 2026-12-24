"""Synthetic inbox only; do not connect this lab to a payment channel."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql
from verify import interrupt, main


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cursor:
        cursor.execute("SELECT VERSION()")
        print("MySQL", cursor.fetchone()[0])
        cursor.execute("SET SESSION sql_mode='STRICT_TRANS_TABLES,NO_ENGINE_SUBSTITUTION'")
        cursor.execute("CREATE DATABASE lab")
        cursor.execute("USE lab")
        cursor.execute("""
            CREATE TABLE inbox (
                merchant INT NOT NULL,
                notification VARBINARY(8) NOT NULL,
                trade VARBINARY(16) NOT NULL,
                PRIMARY KEY (merchant, notification)
            ) ENGINE=InnoDB
        """)

        plain = "INSERT INTO inbox VALUES (%s,%s,%s)"
        ignore = "INSERT IGNORE INTO inbox VALUES (%s,%s,%s)"
        bad = (7, b"NOTICE01X", b"T-WRONG")
        good = (7, b"NOTICE01", b"T-RIGHT")

        def write(sql, args):
            affected = cursor.execute(sql, args)
            cursor.execute("SHOW WARNINGS")
            return affected, tuple(row[1] for row in cursor.fetchall())

        def rows():
            cursor.execute("SELECT merchant, notification, trade FROM inbox ORDER BY merchant")
            return cursor.fetchall()

        assert write(ignore, bad) == (1, (1265,))
        assert rows() == ((7, b"NOTICE01", b"T-WRONG"),)
        assert write(ignore, good) == (0, (1062,))
        assert rows() == ((7, b"NOTICE01", b"T-WRONG"),)
        print("IGNORE: 9-byte key -> 8-byte stored key (1265); real 8-byte key blocked (1062)")

        cursor.execute("DELETE FROM inbox")
        try:
            cursor.execute(plain, bad)
        except pymysql.err.DataError as e:
            assert e.args[0] == 1406, e
        else:
            raise AssertionError("strict INSERT unexpectedly accepted 9-byte key")
        assert rows() == ()
        print("strict INSERT: oversize rejected (1406); no reserved key")

        def receive(merchant, notification, trade):
            if not isinstance(notification, bytes) or not 1 <= len(notification) <= 8:
                return "invalid key bytes"
            try:
                cursor.execute(plain, (merchant, notification, trade))
                return "recorded"
            except pymysql.err.IntegrityError as e:
                if e.args[0] != 1062:
                    raise
            cursor.execute("SELECT trade FROM inbox WHERE merchant=%s AND notification=%s",
                           (merchant, notification))
            existing = cursor.fetchone()
            assert existing is not None, "append-only synthetic inbox"
            return "replay" if existing == (trade,) else "conflict"

        multibyte = "通知单".encode("utf-8")
        assert len(multibyte) == 9
        assert receive(7, multibyte, b"T-WRONG") == "invalid key bytes"
        assert receive(*bad) == "invalid key bytes"
        assert receive(7, b"", b"T-WRONG") == "invalid key bytes"
        assert rows() == ()
        assert receive(*good) == "recorded"
        assert receive(*good) == "replay"
        assert receive(7, b"NOTICE01", b"T-OTHER") == "conflict"
        assert receive(8, b"NOTICE01", b"T-OTHER") == "recorded"
        assert rows() == ((7, b"NOTICE01", b"T-RIGHT"), (8, b"NOTICE01", b"T-OTHER"))
        print("byte guard: 3 UTF-8 characters/9 bytes rejected; correct trade retained")
        print("same key/replay or conflict; another merchant remains independent")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg) for arg in sys.argv[1:]), exercise=exercise)
