CREATE VIRTUAL TABLE product_search USING fts5(
    title,
    content = 'products',
    content_rowid = 'id'
);

CREATE TRIGGER products_search_insert AFTER INSERT ON products
BEGIN
    INSERT INTO product_search(rowid, title) VALUES (new.id, new.title);
END;

CREATE TRIGGER products_search_update AFTER UPDATE ON products
BEGIN
    INSERT INTO product_search(product_search, rowid, title) VALUES ('delete', old.id, old.title);
    INSERT INTO product_search(rowid, title) VALUES (new.id, new.title);
END;

CREATE TRIGGER products_search_delete AFTER DELETE ON products
BEGIN
    INSERT INTO product_search(product_search, rowid, title) VALUES ('delete', old.id, old.title);
END;
