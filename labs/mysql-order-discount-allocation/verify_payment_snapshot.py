"""Read sealed payment evidence while a second InnoDB session publishes a correction."""
from contextlib import closing

import pandas as pd
import pymysql

from payment_lines import CELL, PAYMENT, Seal, audit_payments
from verify_allocation import sql
from verify_payment_lines import evidence


# Append raw records, including legitimate retries. Business keys are checked by the audit.
TABLES = {
    "payments": ("receipt_log", PAYMENT + ["order_id", "status", "received_cents"]),
    "plan": ("assignment_log", CELL + ["planned_cents"]),
    "entries": ("posting_log", CELL + ["entry_id", "entry_cents"]),
}


def create(db):
    sql(db, """CREATE TABLE settlement_seal (
        batch_id VARCHAR(64) PRIMARY KEY, state VARCHAR(16) NOT NULL,
        payments BIGINT NOT NULL, cells BIGINT NOT NULL, entries BIGINT NOT NULL
    ) ENGINE=InnoDB COLLATE=utf8mb4_0900_bin""")
    sql(db, """CREATE TABLE current_settlement (
        slot INT PRIMARY KEY, batch_id VARCHAR(64) NOT NULL,
        FOREIGN KEY (batch_id) REFERENCES settlement_seal(batch_id)
    ) ENGINE=InnoDB COLLATE=utf8mb4_0900_bin""")
    for table, fields in TABLES.values():
        columns = ", ".join(f"{key} VARCHAR(64) NOT NULL" for key in fields[:-1])
        sql(db, f"""CREATE TABLE {table} (
            id BIGINT AUTO_INCREMENT PRIMARY KEY, batch_id VARCHAR(64) NOT NULL,
            currency VARCHAR(3) NOT NULL, {columns}, {fields[-1]} BIGINT NOT NULL,
            FOREIGN KEY (batch_id) REFERENCES settlement_seal(batch_id)
        ) ENGINE=InnoDB COLLATE=utf8mb4_0900_bin""")


def publish(db, batch, *, rollback=False):
    """Single fixture publisher. Source counts and allocations are supplied, not inferred."""
    seal = batch["seal"]
    db.begin()
    try:
        sql(db, "INSERT INTO settlement_seal VALUES (%s,%s,%s,%s,%s)",
            (seal.batch_id, seal.state, seal.payments, seal.cells, seal.entries))
        for name, (table, fields) in TABLES.items():
            keys = ["batch_id", "currency", *fields]
            query = f"INSERT INTO {table} ({','.join(keys)}) VALUES ({','.join(['%s'] * len(keys))})"
            with db.cursor() as cursor:
                cursor.executemany(query, list(batch[name][keys].itertuples(index=False, name=None)))
        sql(db, """INSERT INTO current_settlement VALUES (1,%s)
                   ON DUPLICATE KEY UPDATE batch_id=%s""", (seal.batch_id, seal.batch_id))
        if rollback:
            db.rollback()
        else:
            db.commit()
    except BaseException:
        db.rollback()
        raise


def current(db):
    return sql(db, "SELECT batch_id FROM current_settlement WHERE slot=1")[0][0]


def snapshot(db, read_frozen, *, batch_id=None, after_seal=lambda: None):
    # Use an idle, dedicated connection. Select the batch once, then bind that exact ID.
    sql(db, "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
    sql(db, "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
    try:
        chosen = current(db) if batch_id is None else batch_id
        rows = sql(db, """SELECT batch_id,state,payments,cells,entries FROM settlement_seal
                          WHERE batch_id=%s""", (chosen,))
        if len(rows) != 1:
            raise ValueError("missing settlement batch")
        result = {"seal": Seal(*rows[0])}
        after_seal()
        if batch_id is None and current(db) != chosen:
            raise AssertionError("reader lost its snapshot")
        for name, (table, fields) in TABLES.items():
            keys = ["batch_id", "currency", *fields]
            records = sql(db, f"SELECT {','.join(keys)} FROM {table} WHERE batch_id=%s ORDER BY id",
                          (chosen,))
            result[name] = pd.DataFrame(records, columns=keys, dtype=object)
        frozen = read_frozen(db)
        return frozen.loc[frozen.order_id == "1"], result
    finally:
        db.rollback()  # Release the read view before computing the report.


def verify_split(cfg, read_frozen, orders, prices, cut):
    def audit(data):
        frozen, source = data
        return audit_payments(orders.loc[orders.order_id == "1"], prices, cut, frozen, **source)

    with (closing(pymysql.connect(database="discount_lab", **cfg)) as reader,
          closing(pymysql.connect(database="discount_lab", **cfg)) as writer):
        for db in (reader, writer):
            assert sql(db, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        create(writer)
        publish(writer, evidence())
        correction = evidence("B2", corrected=True)
        publish(writer, correction, rollback=True)
        assert current(reader) == "B1"
        for table in ["settlement_seal", *(table for table, _ in TABLES.values())]:
            assert sql(reader, f"SELECT COUNT(*) FROM {table} WHERE batch_id='B2'") == ((0,),)

        def switch():
            publish(writer, correction)
            assert current(writer) == "B2"

        before = snapshot(reader, read_frozen, after_seal=switch)
        after = snapshot(reader, read_frozen)
        lines, cells = audit(before)
        assert lines.batch_id.tolist() == ["B1"] * 3
        assert lines.audit_delta.tolist() == [-10, -10, 0]
        assert lines.paid_delta.tolist() == [0, 0, 0]
        assert cells.assignment_delta.tolist() == [-1, 1, 0, 1, -1, 0]
        assert cells.posted_cents.tolist() == [29, 21, 50, 21, 29, 47]
        fixed, corrected = audit(after)
        assert fixed.batch_id.tolist() == ["B2"] * 3 and fixed.paid_delta.eq(0).all()
        assert len(corrected) == 6 and corrected.assignment_delta.eq(0).all()
        # Deliberately combine separately read batches. Equal totals cannot justify this join.
        try:
            audit((before[0], before[1] | {"entries": after[1]["entries"]}))
        except ValueError as exc:
            assert str(exc) == "wrong batch or currency"
        else:
            raise AssertionError("mixed batch accepted")
        for actual, expected in zip(audit(snapshot(reader, read_frozen, batch_id="B1")), (lines, cells)):
            pd.testing.assert_frame_equal(actual, expected)
        print("B1 card=29/21/50 wallet=21/29/47: 197 posted, 0 line errors, 4 assignment errors")
        print("InnoDB: rollback kept B1; reader B1 while writer B2; next B2 errors=0; mixed rejected; B1 replayed")
