-- One publisher at a time for a small, fixed catalog. Install before serving previews.
CREATE TABLE tree_head (
    singleton TINYINT PRIMARY KEY CHECK (singleton = 1),
    version_no BIGINT NOT NULL CHECK (version_no >= 0),
    snapshot_body LONGTEXT NOT NULL
) ENGINE=InnoDB;
INSERT INTO tree_head VALUES (1, 0, '{}');
