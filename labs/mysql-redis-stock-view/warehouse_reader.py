"""Two fixed warehouses, one private hash per SKU. Requires decoded Redis replies."""
from pathlib import Path
from uuid import uuid4

LUA = Path(__file__).with_name("warehouse_event.lua").read_text()


class UnconfirmedStock(Exception):
    """Do not present an unverified quantity, including zero."""


def primary_rows(db, sku):
    """Use an idle primary connection in autocommit mode, outside any explicit transaction."""
    with db.cursor() as cur:
        cur.execute("""SELECT warehouse,revision,units FROM stock_by_warehouse
                       WHERE sku=%s ORDER BY warehouse""", (sku,))
        return cur.fetchall()


def read_total(cache, sku, read_snapshot, *, attempts=3):
    """read_snapshot(sku) must issue one fresh ordered read on the primary each time."""
    key = f"stock:warehouse-total:{sku}"
    for _ in range(attempts):
        proposed = uuid4().hex
        result = cache.eval(LUA, 1, key, "begin", proposed)
        if result == ["INCOMPLETE"]:
            # Another reader may already have repaired this key or started a load.
            result = cache.eval(LUA, 1, key, "repair", proposed)
        if result[0] == "HIT":
            return int(result[1])
        if result[0] != "LOAD":
            raise UnconfirmedStock(result[0])

        # Never reuse a snapshot captured before the returned load token.
        rows = read_snapshot(sku)
        if [row[0] for row in rows] != ["east", "west"]:
            raise UnconfirmedStock("missing or unexpected warehouse")
        _, er, eq = rows[0]
        _, wr, wq = rows[1]
        status = cache.eval(LUA, 1, key, "fill", result[1], er, eq, wr, wq)
        if status == "APPLIED":
            return eq + wq
        if status not in ("STALE", "TOKEN_LOST", "INCOMPLETE"):
            raise UnconfirmedStock(status)
    raise UnconfirmedStock("retry budget exhausted")
