CREATE TABLE price_catalog_revision (
    scope_id TINYINT PRIMARY KEY,
    generation BIGINT NOT NULL CHECK (generation > 0)
) ENGINE=InnoDB;
INSERT INTO price_catalog_revision (scope_id, generation) VALUES (1, 1);
