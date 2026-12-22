-- A fresh, single-store database. Run staging.sql first.
CREATE TABLE public_category (
    category_id INTEGER PRIMARY KEY CHECK (category_id > 0),
    parent_id INTEGER REFERENCES public_category(category_id) DEFERRABLE INITIALLY DEFERRED,
    name TEXT NOT NULL,
    path TEXT NOT NULL
) STRICT, WITHOUT ROWID;

CREATE TABLE sku_assignment (
    sku TEXT PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES public_category(category_id) DEFERRABLE INITIALLY DEFERRED,
    version INTEGER NOT NULL CHECK (version > 0)
) STRICT, WITHOUT ROWID;

-- Never prune these in this example. A retired identity cannot be recycled.
CREATE TABLE retired_category (
    category_id INTEGER PRIMARY KEY,
    retired_at INTEGER NOT NULL
) STRICT, WITHOUT ROWID;

-- Append-only. The largest revision is the current catalog.
CREATE TABLE release_receipt (
    revision INTEGER PRIMARY KEY CHECK (revision > 0),
    request_key TEXT NOT NULL UNIQUE,
    approved_payload TEXT NOT NULL
) STRICT, WITHOUT ROWID;
