-- One authoritative revision per product, including deleted IDs.
CREATE TABLE product_title_versions (
    product_id INTEGER PRIMARY KEY CHECK (product_id > 0),
    revision INTEGER NOT NULL CHECK (typeof(revision) = 'integer' AND revision > 0),
    title TEXT CHECK (title IS NULL OR (length(title) > 0 AND instr(title, char(0)) = 0))
);
