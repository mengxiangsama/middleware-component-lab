CREATE TABLE audit_work (
    box_id INT NOT NULL,
    revision INT NOT NULL,
    gift VARCHAR(40) NOT NULL,
    state ENUM('PENDING','DONE','REVIEW') NOT NULL DEFAULT 'PENDING',
    PRIMARY KEY (box_id, revision),
    KEY due (state, box_id, revision)
) ENGINE=InnoDB;

CREATE TABLE publication_audit (
    box_id INT NOT NULL,
    revision INT NOT NULL,
    gift VARCHAR(40) NOT NULL,
    PRIMARY KEY (box_id, revision)
) ENGINE=InnoDB;
