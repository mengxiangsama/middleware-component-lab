"""One local DuckDB file per source and reporting scope. Serialize all writers."""
from reconcile import reconcile


def ingest(db, paths):
    db.execute("BEGIN TRANSACTION")
    try:
        db.execute("""
            CREATE TABLE IF NOT EXISTS observed (
                event VARCHAR, order_id VARCHAR, revision VARCHAR, status VARCHAR,
                PRIMARY KEY (event, order_id, revision, status)
            )
        """)
        for path in paths:
            accepted, conflicts = reconcile([path])
            groups = {k: [v] for k, v in accepted.items()} | conflicts
            for event, variants in groups.items():
                for order, version, status in variants:
                    db.execute("INSERT INTO observed VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",
                               [event, order, str(version), status])
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


def report(db):
    """Return one row per distinct variant, including all evidence for disputed events."""
    return db.execute("""
        SELECT event, order_id, revision, status, count(*) OVER (PARTITION BY event) > 1 AS disputed
        FROM observed ORDER BY event, order_id, revision, status
    """).fetchall()
