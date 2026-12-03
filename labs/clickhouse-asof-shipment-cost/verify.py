"""Match fictional shipments to historically effective supplier costs."""

from contextlib import closing
from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import chdb
from chdb.session import Session


LAB = Path(__file__).resolve().parent
EXPECTED = [
    ("shipment-101", "supplier-a", "sku-a", 3, None, None, None),
    ("shipment-102", "supplier-a", "sku-a", 2, "2026-04-02 02:00:00", Decimal("11.20"), Decimal("22.40")),
    ("shipment-103", "supplier-a", "sku-a", 4, "2026-04-02 02:00:00", Decimal("11.20"), Decimal("44.80")),
    ("shipment-104", "supplier-a", "sku-a", 3, "2026-04-02 05:00:00", Decimal("13.45"), Decimal("40.35")),
    ("shipment-105", "supplier-b", "sku-a", 1, "2026-04-02 01:00:00", Decimal("77.00"), Decimal("77.00")),
    ("shipment-106", "supplier-a", "sku-b", 3, "2026-04-02 01:00:00", Decimal("0.00"), Decimal("0.00")),
]


def amount(value):
    return None if value is None else Decimal(value)


def verify(session):
    version = str(session.query("SELECT version()", "TSV")).strip()
    print(f"chDB {chdb.__version__}, ClickHouse {version}")

    for statement in (LAB / "setup.sql").read_text(encoding="utf-8").split(";"):
        if statement.strip():
            session.query(statement)

    sql = (LAB / "query.sql").read_text(encoding="utf-8")
    output = str(session.query(sql, "JSONEachRow"))
    rows = [json.loads(line, parse_float=Decimal) for line in output.splitlines()]
    actual = [
        (
            row["shipment_id"], row["supplier_id"], row["sku"], row["quantity"],
            row["cost_effective_at"], amount(row["unit_cost"]), amount(row["shipment_cost"]),
        )
        for row in rows
    ]
    if actual != EXPECTED:
        raise AssertionError(f"Unexpected historical costs\nExpected {EXPECTED!r}\nActual {actual!r}")

    print("shipment\tsupplier\tsku\tquantity\tcost_effective_at\tunit_cost\tshipment_cost")
    for shipment, supplier, sku, quantity, effective_at, unit_cost, shipment_cost in actual:
        columns = [shipment, supplier, sku, str(quantity), effective_at or "NULL"]
        columns.extend("NULL" if value is None else f"{value:.2f}"
                       for value in (unit_cost, shipment_cost))
        print("\t".join(columns))


if __name__ == "__main__":
    with TemporaryDirectory(prefix="mcl-clickhouse-asof-data-") as scratch:
        with closing(Session(str(Path(scratch) / "session"))) as session:
            verify(session)
