"""Ingest original JSON text into an existing, local DuckDB patch history."""
import json

import duckdb


class PatchConflict(ValueError):
    """Do not infer a winner between different payloads at one revision."""


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate JSON member")
        obj[key] = value
    return obj


def invalid_constant(_):
    raise ValueError("non-standard JSON number")


def validate(order, revision, raw):
    if not isinstance(order, str) or not order or order != order.strip():
        raise ValueError("expected an exact, nonempty text order ID")
    if type(revision) is not int or not 1 <= revision <= 2**31 - 1:
        raise ValueError("expected a positive INTEGER revision")
    if not isinstance(raw, str):
        raise ValueError("provide the original decoded JSON text")
    # Inspect the original pairs, including escaped names, before dict conversion.
    patch = json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid_constant)
    if not isinstance(patch, dict):
        raise ValueError("expected an object")
    if "tracking" in patch:
        value = patch["tracking"]
        if value is not None and (not isinstance(value, str) or not value or value != value.strip()):
            raise ValueError("tracking must be null or a nonempty, unpadded string")


def apply_batch(path, rows):
    """Return inserted and replayed counts only after COMMIT. Own this connection."""
    inserted = replayed = 0
    with duckdb.connect(str(path)) as db:
        db.execute("BEGIN TRANSACTION")
        try:
            for order, revision, raw in rows:
                validate(order, revision, raw)
                previous = db.execute(
                    "SELECT payload::VARCHAR FROM patches WHERE order_id=? AND revision=?",
                    [order, revision],
                ).fetchone()
                if previous is None:
                    # Bind the original text, not a re-serialized object.
                    db.execute("INSERT INTO patches VALUES (?, ?, ?)", [order, revision, raw])
                    inserted += 1
                elif previous[0] == raw:
                    replayed += 1
                else:
                    raise PatchConflict("same order and revision, different JSON text")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        # A concurrent key conflict can surface at COMMIT. Do not mask that
        # failure with a second ROLLBACK. Close and recheck from a fresh connection.
        db.execute("COMMIT")
    return inserted, replayed
