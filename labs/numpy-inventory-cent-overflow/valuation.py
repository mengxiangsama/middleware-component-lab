"""Value a sealed stocktake once, using a batch-specific cut of the approved cost book."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import numpy as np

from value import inventory_value_cents, MAX_BIGINT


def value_batch(path, batch, prices):
    """prices contains (batch, warehouse, sku, cents) exactly for the nonzero deltas."""
    if type(batch) is not str or not batch.strip():
        raise ValueError("missing batch")
    costs = {}
    for source, warehouse, sku, cents in prices:
        key = warehouse, sku
        if (source != batch or not all(type(x) is str and x.strip() for x in key)
                or key in costs or type(cents) is not int or not 0 <= cents <= MAX_BIGINT):
            raise ValueError("invalid or duplicate batch cost")
        costs[key] = cents
    uri = Path(path).resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, timeout=4, isolation_level=None,
                                 autocommit=sqlite3.LEGACY_TRANSACTION_CONTROL)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT report FROM sealed WHERE batch=?", (batch,)).fetchone()
        if row is None:
            raise ValueError("not sealed")
        deltas = json.loads(row[0])
        if len(costs) != len(deltas) or set(costs) != {(w, s) for w, s, _ in deltas}:
            raise ValueError("cost keys differ from sealed differences")
        lines = sorted([w, s, n, costs[w, s]] for w, s, n in deltas)
        snapshot = json.dumps(lines)
        db.execute("""CREATE TABLE IF NOT EXISTS stocktake_value(
            batch TEXT PRIMARY KEY NOT NULL, lines TEXT NOT NULL,
            gain INTEGER NOT NULL, loss INTEGER NOT NULL)""")
        prior = db.execute("SELECT lines, gain, loss FROM stocktake_value WHERE batch=?",
                           (batch,)).fetchone()
        if prior:
            if prior[0] != snapshot:
                raise ValueError("changed valuation")
            return prior[1], prior[2]

        def subtotal(sign):
            pairs = [(abs(n), c) for _, _, n, c in lines if n * sign > 0]
            if any(q > MAX_BIGINT for q, _ in pairs):
                raise OverflowError("quantity exceeds signed BIGINT")
            return inventory_value_cents(np.array([q for q, _ in pairs], dtype=np.int64),
                                         np.array([c for _, c in pairs], dtype=np.int64))

        gain, loss = subtotal(1), subtotal(-1)
        db.execute("INSERT INTO stocktake_value VALUES (?,?,?,?)", (batch, snapshot, gain, loss))
        return gain, loss
