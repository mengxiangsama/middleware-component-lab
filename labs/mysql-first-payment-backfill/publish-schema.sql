-- Install before ingestion. Existing data requires a coordinated bootstrap.
CREATE TABLE first_report_head (
    id TINYINT UNSIGNED PRIMARY KEY CHECK (id = 1),
    source_generation BIGINT UNSIGNED NOT NULL,
    published_generation BIGINT UNSIGNED NULL
) ENGINE=InnoDB;
INSERT INTO first_report_head VALUES (1, 0, NULL);
CREATE TABLE first_report_day (
    generation BIGINT UNSIGNED NOT NULL,
    scope_key ENUM('site','mall','draw') NOT NULL,
    day_local DATE NOT NULL,
    first_payers BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (generation, scope_key, day_local)
) ENGINE=InnoDB;
-- Dirty marker rolls back along with the impact and the first-payment fact.
CREATE TRIGGER first_report_dirty AFTER INSERT ON first_day_impact
FOR EACH ROW UPDATE first_report_head
SET source_generation=source_generation+1 WHERE id=1;
