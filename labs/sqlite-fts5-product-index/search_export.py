"""Bounded, exact point-in-time export of matching product IDs and titles."""


import sqlite3
from contextlib import closing
from pathlib import Path


class ExportTooLarge(ValueError):
    pass


def capture_titles(db, term, max_rows, *, substring=False):
    """Mirror search_titles on an idle connection, with an all-or-nothing row cap."""
    if type(substring) is not bool:
        raise ValueError("substring must be a boolean")
    if type(max_rows) is not int or not 1 <= max_rows <= 10_000:
        raise ValueError("max_rows must be 1..10000")
    if not isinstance(term, str) or not term.strip() or "\x00" in term:
        raise ValueError("expected a nonempty search without NUL")
    # This rejects explicit transactions only. An unfinished SELECT can pin a snapshot.
    if db.in_transaction:
        raise ValueError("export requires its own idle connection")
    if substring:
        sql = "SELECT id, title FROM products WHERE instr(title, ?) > 0 ORDER BY id LIMIT ?"
        query = term
    else:
        sql = ("SELECT rowid, title FROM product_search WHERE product_search MATCH ? "
               "ORDER BY rowid LIMIT ?")
        query = '"' + term.replace('"', '""') + '"'
    # Filter before limiting. Finish this statement before handing rows to a slow writer.
    rows = db.execute(sql, (query, max_rows + 1)).fetchall()
    if len(rows) > max_rows:
        raise ExportTooLarge("narrow the search or use a separately designed offline export")
    return tuple(rows)


def capture_from_file(path, term, max_rows, *, substring=False):
    """Use a trusted local database path, never a caller-supplied URI or pooled reader."""
    uri = Path(path).resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, isolation_level=None, timeout=1)) as db:
        return capture_titles(db, term, max_rows, substring=substring)
