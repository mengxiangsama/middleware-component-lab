CREATE TABLE listing_draft (
    id BIGINT PRIMARY KEY,
    expected_active BIGINT NOT NULL,
    expected_count BIGINT NOT NULL CHECK(expected_count >= 0),
    expected_sha BINARY(32) NOT NULL,
    state ENUM('BUILDING','SEALED','PUBLISHED') NOT NULL DEFAULT 'BUILDING'
) ENGINE=InnoDB;
CREATE TABLE listing_row (
    release_id BIGINT NOT NULL,
    sku BIGINT NOT NULL CHECK(sku > 0),
    spu BIGINT NOT NULL CHECK(spu > 0),
    cents BIGINT CHECK(cents >= 0),
    PRIMARY KEY(release_id, sku),
    FOREIGN KEY(release_id) REFERENCES listing_draft(id)
) ENGINE=InnoDB;
CREATE TABLE listing_pointer (
    id TINYINT PRIMARY KEY CHECK(id = 1),
    active BIGINT NOT NULL,
    FOREIGN KEY(active) REFERENCES listing_draft(id)
) ENGINE=InnoDB;
