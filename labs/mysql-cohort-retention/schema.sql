CREATE TABLE signup_fact (
    member_id BIGINT UNSIGNED PRIMARY KEY,
    signup_day DATE NOT NULL,
    INDEX ix_signup_day (signup_day)
) ENGINE=InnoDB;

CREATE TABLE visit_fact (
    event_id BIGINT UNSIGNED PRIMARY KEY,
    member_id BIGINT UNSIGNED NOT NULL,
    activity_day DATE NOT NULL,
    INDEX ix_member_day (member_id, activity_day)
) ENGINE=InnoDB;

-- Each row is a completion marker for the exact activity fact/view used here.
-- Missing rows mean unknown. A later completed date does not fill a gap.
CREATE TABLE activity_complete (
    activity_day DATE PRIMARY KEY
) ENGINE=InnoDB;
