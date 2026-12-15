CREATE TABLE activity_view (
    version_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    viewer BIGINT NOT NULL,
    filter_key VARBINARY(128) NOT NULL,
    page_size INT NOT NULL CHECK (page_size BETWEEN 1 AND 100),
    total INT NOT NULL CHECK (total BETWEEN 0 AND 200),
    created_ms BIGINT NOT NULL,
    expires_ms BIGINT NOT NULL,
    CHECK (expires_ms > created_ms),
    INDEX (expires_ms, version_id)
) ENGINE=InnoDB;

CREATE TABLE activity_view_item (
    version_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    ordinal_no INT NOT NULL CHECK (ordinal_no BETWEEN 1 AND 200),
    activity_id BIGINT NOT NULL,
    PRIMARY KEY (version_id, ordinal_no),
    UNIQUE (version_id, activity_id),
    FOREIGN KEY (version_id) REFERENCES activity_view(version_id) ON DELETE CASCADE
) ENGINE=InnoDB;
