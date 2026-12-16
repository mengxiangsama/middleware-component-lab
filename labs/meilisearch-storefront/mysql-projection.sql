CREATE TABLE catalog_title (
    sku VARCHAR(24) PRIMARY KEY,
    revision BIGINT UNSIGNED NOT NULL CHECK (revision > 0),
    title VARCHAR(160),
    CHECK (title IS NULL OR CHAR_LENGTH(TRIM(title)) > 0)
) ENGINE=InnoDB;
CREATE TABLE search_progress (
    sku VARCHAR(24) PRIMARY KEY,
    applied BIGINT UNSIGNED NOT NULL,
    FOREIGN KEY (sku) REFERENCES catalog_title(sku)
) ENGINE=InnoDB;
