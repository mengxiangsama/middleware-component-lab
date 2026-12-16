"""Bounded, exact point-in-time export of matching product IDs and titles."""


class ExportTooLarge(ValueError):
    pass


def capture_titles(db, term, max_rows):
    if type(max_rows) is not int or not 1 <= max_rows <= 10_000:
        raise ValueError("max_rows must be 1..10000")
    if not isinstance(term, str) or not term.strip() or "\x00" in term:
        raise ValueError("expected a nonempty phrase without NUL")
    if db.in_transaction:
        raise ValueError("export requires its own idle connection")
    phrase = '"' + term.replace('"', '""') + '"'
    # One statement reads ID and emitted title together, then fully consumes the
    # cursor. It must not be returned to a slow file or network consumer.
    rows = db.execute(
        "SELECT rowid, title FROM product_search WHERE product_search MATCH ? "
        "ORDER BY rowid LIMIT ?", (phrase, max_rows + 1),
    ).fetchall()
    if len(rows) > max_rows:
        raise ExportTooLarge("narrow the search or use a separately designed offline export")
    return tuple(rows)
