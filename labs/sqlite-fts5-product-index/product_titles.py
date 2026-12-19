"""SQLite title imports and index repair for the products schema in index.sql."""
from contextlib import contextmanager


UPSERT = """
    INSERT INTO products(id, title) VALUES (?, ?)
    ON CONFLICT(id) DO UPDATE SET title = excluded.title
    WHERE products.title IS NOT excluded.title
"""
CHECK = "INSERT INTO product_search(product_search, rank) VALUES ('integrity-check', 1)"


@contextmanager
def write_batch(db):
    """Own a short transaction. Use an idle connection with isolation_level=None."""
    if db.in_transaction:
        raise ValueError("caller already has a transaction")
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        # In rollback-journal mode a busy COMMIT can leave the transaction open.
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def validate_id(product_id):
    # A bound NULL on an INTEGER PRIMARY KEY would allocate a new ID.
    if type(product_id) is not int or not (0 < product_id < 2**63):
        raise ValueError("expected a stable positive integer ID")


def validate_title(title):
    if not isinstance(title, str) or not title.strip() or "\x00" in title:
        raise ValueError("expected a nonempty title without NUL")


def require_unmanaged_suppliers(db):
    # All legacy title writers must check this after acquiring the write lock.
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='title_owners'").fetchone():
        raise ValueError("use the supplier-aware import on this catalog")


def has_versions(db):
    return db.execute(
        "SELECT 1 FROM main.sqlite_schema WHERE name='product_title_versions' COLLATE NOCASE"
    ).fetchone() is not None


def import_titles(db, rows):
    """Accept one ordered batch of authoritative (product ID, title) pairs."""
    with write_batch(db):
        require_unmanaged_suppliers(db)
        if has_versions(db):
            raise ValueError("use the versioned import on this catalog")
        for product_id, title in rows:
            validate_id(product_id)
            validate_title(title)
            db.execute(UPSERT, (product_id, title))


def rebuild_index(db):
    """Use only after checking the source table and fixing every writer."""
    with write_batch(db):
        db.execute("INSERT INTO product_search(product_search) VALUES ('rebuild')")
        db.execute(CHECK)


def search_titles(db, text, *, substring=False):
    """Return products in ID order. FTS phrase and literal substring differ."""
    if not text.strip() or "\x00" in text:
        raise ValueError("expected a nonempty search without NUL")
    if substring:
        return db.execute(
            "SELECT id, title FROM products WHERE instr(title, ?) > 0 ORDER BY id",
            (text,),
        ).fetchall()
    # MATCH still parses the bound value. Treat input as a phrase, not operators.
    phrase = '"' + text.replace('"', '""') + '"'
    return db.execute(
        "SELECT rowid, title FROM product_search WHERE product_search MATCH ? ORDER BY rowid",
        (phrase,),
    ).fetchall()
