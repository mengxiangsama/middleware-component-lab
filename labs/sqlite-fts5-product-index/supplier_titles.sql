-- One complete state per enrolled product and supplier. NULL title means deleted.
CREATE TABLE supplier_titles (
    product_id INTEGER NOT NULL CHECK (typeof(product_id) = 'integer' AND product_id > 0),
    supplier INTEGER NOT NULL CHECK (typeof(supplier) = 'integer' AND supplier > 0),
    revision INTEGER NOT NULL CHECK (typeof(revision) = 'integer' AND revision > 0),
    title TEXT CHECK (title IS NULL OR (length(title) > 0 AND instr(title, char(0)) = 0)),
    PRIMARY KEY (product_id, supplier)
) WITHOUT ROWID;

CREATE TABLE title_owners (
    product_id INTEGER PRIMARY KEY,
    supplier INTEGER NOT NULL,
    generation INTEGER NOT NULL CHECK (typeof(generation) = 'integer' AND generation > 0),
    FOREIGN KEY (product_id, supplier) REFERENCES supplier_titles(product_id, supplier)
);
