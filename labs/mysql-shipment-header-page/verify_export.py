"""Distinguish NULL-exclusion and LEFT JOIN channel filtering on real MySQL."""
import signal
import sys
from contextlib import closing
from pathlib import Path

import pymysql
from verify import interrupt, main

QUERY = Path(__file__).with_name("export-scope.sql").read_text()


def exercise(cfg, data, followup=None):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        def run(sql, params=None):
            cur.execute(sql, params)
            return cur.fetchall() if cur.description else ()

        print("MySQL", run("SELECT VERSION()")[0][0])
        run("CREATE DATABASE shipment_export")
        run("USE shipment_export")
        run("""CREATE TABLE shipment (
                 id INT PRIMARY KEY, tenant_id INT NOT NULL, member_id INT NULL,
                 gift_id INT NOT NULL, delivery_type INT NOT NULL
               ) ENGINE=InnoDB""")
        run("""CREATE TABLE anchor_member (
                 tenant_id INT NOT NULL, member_id INT NULL,
                 INDEX membership (tenant_id,member_id)
               ) ENGINE=InnoDB""")
        run("""CREATE TABLE gift (
                 tenant_id INT NOT NULL, id INT NOT NULL, channel INT NULL,
                 PRIMARY KEY (tenant_id,id)
               ) ENGINE=InnoDB""")
        run("INSERT INTO gift VALUES (1,11,3),(1,13,9),(1,14,NULL),(2,12,3)")
        run("INSERT INTO anchor_member VALUES (1,2),(1,2),(1,NULL),(2,1)")
        run("""INSERT INTO shipment VALUES
               (101,1,1,11,1),(102,1,2,11,1),(103,1,3,12,1),(104,1,NULL,11,1),
               (105,1,5,13,1),(106,1,6,14,1),(107,1,1,11,2),(108,2,3,12,1)""")

        base = ("SELECT s.id FROM shipment s LEFT JOIN gift g ON g.tenant_id=s.tenant_id "
                "AND g.id=s.gift_id WHERE s.tenant_id=1 AND s.delivery_type=1")
        old_member = (" AND s.member_id NOT IN (SELECT a.member_id FROM anchor_member a "
                      "WHERE a.tenant_id=s.tenant_id)")
        exclude_channel = " AND g.channel NOT IN (8,9)"
        explicit_exists = (" AND s.member_id IS NOT NULL AND NOT EXISTS "
                           "(SELECT 1 FROM anchor_member a WHERE a.tenant_id=s.tenant_id "
                           "AND a.member_id=s.member_id)")
        sorted_by = " ORDER BY s.id"
        assert run(base + sorted_by) == ((101,), (102,), (103,), (104,), (105,), (106,))
        assert run(base + old_member + exclude_channel) == ()
        assert run(base + explicit_exists + sorted_by) == ((101,), (103,), (105,), (106,))
        assert run(base + explicit_exists + exclude_channel) == ((101,),)
        print("base 6; NOT IN with one right-side NULL returns 0; known non-anchor 4; known allowed channel 1")

        def check(policy, expected, *, tenant=1, type_=1):
            assert policy in {"known", "include_unknown_channel", "audit"}
            got = run(QUERY, {"policy": policy, "tenant": tenant, "type": type_})
            assert got == expected, got
            print(f"tenant={tenant} type={type_} {policy}: {got}")

        check("audit", ((101,"READY"), (102,"ANCHOR"), (103,"GIFT_NOT_FOUND"),
                        (104,"UNKNOWN_BUYER"), (105,"BLOCKED_CHANNEL"), (106,"UNKNOWN_CHANNEL")))
        check("known", ((101,"READY"),))
        check("include_unknown_channel", ((101,"READY"), (103,"GIFT_NOT_FOUND"),
                                          (106,"UNKNOWN_CHANNEL")))
        check("known", ((107,"READY"),), type_=2)
        check("known", ((108,"READY"),), tenant=2)

        # Equivalent anti-filter only when explicitly rejecting NULL on both sides.
        sanitized = (" AND s.member_id IS NOT NULL AND s.member_id NOT IN "
                     "(SELECT a.member_id FROM anchor_member a WHERE a.tenant_id=s.tenant_id "
                     "AND a.member_id IS NOT NULL)")
        assert run(base + sanitized + sorted_by) == ((101,), (103,), (105,), (106,))
        if followup is not None:
            # Isolated tenant for exact channel and selected-only intersections.
            run("INSERT INTO gift VALUES (3,21,3),(3,22,4),(3,23,9),(3,24,NULL)")
            run("""INSERT INTO shipment VALUES
                   (201,3,1,21,1),(202,3,2,22,1),(203,3,3,23,1),
                   (204,3,4,24,1),(205,3,5,21,1)""")
            followup(cfg, data)
        run("DELETE FROM anchor_member WHERE tenant_id=1 AND member_id IS NULL")
        assert run(base + old_member + exclude_channel) == ((101,),)
        check("known", ((101,"READY"),))


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
