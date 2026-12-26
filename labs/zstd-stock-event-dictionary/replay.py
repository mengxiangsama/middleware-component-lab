"""Local display only. Bootstrap from an authoritative snapshot before consuming events."""
import json
import subprocess

DDL = """
CREATE TABLE display(
    warehouse TEXT NOT NULL, sku TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision > 0),
    listed INTEGER NOT NULL CHECK(listed IN (0,1)),
    quantity INTEGER NOT NULL CHECK(quantity >= 0),
    PRIMARY KEY(warehouse, sku)
) STRICT
"""


def apply_frame(db, dictionaries, label, frame):
    """Use a dedicated, idle sqlite3 connection with default transaction handling."""
    if db.in_transaction or db.isolation_level is None:
        raise ValueError("need idle transactional connection")
    dictionary = dictionaries.get(label)
    if dictionary is None:
        return "NEED_DICTIONARY"
    result = subprocess.run(["zstd", "-q", "-T1", "-d", "-D", str(dictionary), "-c"],
                            input=frame, capture_output=True, timeout=10)
    if result.returncode:
        return "DECODE_FAILED"
    row = json.loads(result.stdout)
    key = (row["merchantWarehouseCode"], row["merchantProductSku"])
    rev, listed, qty = row["stockRevision"], row["listed"], row["newAvailableQuantity"]
    if (row["eventType"] != "WAREHOUSE_STOCK_QUANTITY_CHANGED"
            or type(row["inventoryEventVersion"]) is not int or row["inventoryEventVersion"] != 4
            or any(type(k) is not str or not k.strip() for k in key)
            or type(rev) is not int or not 0 < rev < 2**63 or type(listed) is not bool
            or type(qty) is not int or not 0 <= qty < 2**63):
        raise ValueError("invalid stock snapshot")

    with db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT revision, listed, quantity FROM display WHERE warehouse=? AND sku=?",
                         key).fetchone()
        if old is None:
            return "NEED_BASELINE"
        if rev < old[0]:
            return "STALE"
        if rev == old[0]:
            return "DUPLICATE" if old[1:] == (listed, qty) else "CONFLICT"
        db.execute("UPDATE display SET revision=?, listed=?, quantity=? WHERE warehouse=? AND sku=?",
                   (rev, listed, qty, *key))
        return "UPDATED"
