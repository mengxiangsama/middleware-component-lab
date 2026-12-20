-- Preserve missing IDs as errors instead of generating a replacement rowid.
CREATE TABLE staging_category (
    category_id INTEGER PRIMARY KEY CHECK(category_id > 0),
    parent_id INTEGER CHECK(parent_id > 0),
    name TEXT NOT NULL CHECK(length(name) > 0)
) STRICT, WITHOUT ROWID;
