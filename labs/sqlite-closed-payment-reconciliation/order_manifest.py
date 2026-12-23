"""Check an independently approved, whole-store order export before a local upgrade."""
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

from verify import install_guard_in_transaction

MAX_BYTES = 8 * 1024 * 1024
MAX_ORDERS = 20_000


@dataclass(frozen=True)
class Approval:
    """Supplied independently of the file being checked, never inferred from orders."""
    merchant: str
    cutoff: str
    count: int
    sha256: str


class OrderMismatch(ValueError):
    def __init__(self, differences):
        self.counts = Counter()
        self.examples = defaultdict(list)
        for kind, order_id in differences:
            self.counts[kind] += 1
            if len(self.examples[kind]) < 5:
                self.examples[kind].append(order_id)
        # Keep identifiers out of the default error message.
        super().__init__(f"orders differ: {dict(self.counts)}")


def load_export(path, approval, merchant, cutoff):
    if (not all(type(x) is str and x.strip() for x in (merchant, cutoff))
            or (merchant, cutoff) != (approval.merchant, approval.cutoff)):
        raise ValueError("wrong scope")
    if type(approval.count) is not int or not 1 <= approval.count <= MAX_ORDERS:
        raise ValueError("bad order count")
    with Path(path).open("rb") as source:
        raw = source.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("export too large")
    if hashlib.sha256(raw).hexdigest() != approval.sha256:
        raise ValueError("export changed")
    lines = raw.decode("utf-8").removesuffix("\n").split("\n")
    if len(lines) != approval.count + 1:
        raise ValueError("incomplete export")
    if json.loads(lines[0]) != ["orders-v1", merchant, cutoff]:
        raise ValueError("wrong header")
    rows = []
    for line in lines[1:]:
        row = json.loads(line)
        if not isinstance(row, list) or len(row) != 6:
            raise ValueError("invalid order")
        order, trade, currency, amount, state, reserved = row
        if (not all(type(x) is str and x.strip() and "\0" not in x
                    for x in (order, trade, currency))
                or type(amount) is not int or not 0 < amount < 2**63
                or state not in ("PENDING", "PAID")
                or type(reserved) is not int or not 0 <= reserved < 2**63):
            raise ValueError("invalid order")
        rows.append(row)
    return rows


# Never collapse duplicate order IDs or trade references during import.
STAGE = """
CREATE TEMP TABLE approved_orders (
    id TEXT PRIMARY KEY, trade TEXT NOT NULL UNIQUE, currency TEXT NOT NULL,
    amount_minor INTEGER NOT NULL, state TEXT NOT NULL, reserved INTEGER NOT NULL
) STRICT
"""

DIFFERENCES = """
SELECT 'missing' AS kind, e.id AS id
  FROM temp.approved_orders e LEFT JOIN main.orders o ON o.id = e.id
 WHERE o.id IS NULL
UNION ALL
SELECT 'extra', o.id
  FROM main.orders o LEFT JOIN temp.approved_orders e ON e.id = o.id
 WHERE e.id IS NULL
UNION ALL
SELECT 'changed', e.id
  FROM temp.approved_orders e JOIN main.orders o ON o.id = e.id
 WHERE (o.trade, o.currency, o.amount_minor, o.state, o.reserved)
    IS NOT (e.trade, e.currency, e.amount_minor, e.state, e.reserved)
ORDER BY kind, id
"""


def require_match(conn):
    mismatch = OrderMismatch(conn.execute(DIFFERENCES))
    if mismatch.counts:
        raise mismatch


def checked_upgrade(conn, path, approval, *, merchant, cutoff):
    """Use a dedicated, idle connection to the selected merchant's existing database."""
    if conn.in_transaction or conn.isolation_level is not None:
        raise ValueError("need idle connection with isolation_level=None")
    if conn.execute("PRAGMA foreign_keys").fetchone() != (1,):
        raise ValueError("enable foreign keys first")
    # Hash and parse the same bytes before reserving the writer. Only small batches.
    rows = load_export(path, approval, merchant, cutoff)
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(STAGE)
        conn.executemany("INSERT INTO temp.approved_orders VALUES (?,?,?,?,?,?)", rows)
        require_match(conn)  # Also on a retry when the guards already exist.
        changed = install_guard_in_transaction(conn)
        require_match(conn)  # Catch side effects of a legacy review trigger.
        conn.execute("DROP TABLE temp.approved_orders")
        conn.execute("COMMIT")
        return changed
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
