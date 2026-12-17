-- An isolated offline database. The initial signup snapshot and reporting rules stay fixed.
CREATE TABLE members (
    member_id VARCHAR PRIMARY KEY,
    signup_day DATE NOT NULL
);

CREATE TABLE sealed_batch (
    batch_no BIGINT PRIMARY KEY CHECK (batch_no > 0),
    available_at TIMESTAMPTZ NOT NULL UNIQUE
);

-- Only normalized, qualified payments, with an ID unique across sources.
CREATE TABLE payment_fact (
    event_id VARCHAR PRIMARY KEY,
    member_id VARCHAR NOT NULL,
    product VARCHAR NOT NULL CHECK (product IN ('draw', 'mall')),
    paid_at TIMESTAMPTZ NOT NULL,
    batch_no BIGINT NOT NULL REFERENCES sealed_batch(batch_no)
);

-- A verified invalid fact, not a refund. At most one permanent void per payment.
CREATE TABLE fact_void (
    correction_id VARCHAR PRIMARY KEY,
    event_id VARCHAR NOT NULL UNIQUE REFERENCES payment_fact(event_id),
    batch_no BIGINT NOT NULL REFERENCES sealed_batch(batch_no)
);

-- Both inputs must see the same batch. Rank only the surviving full history.
CREATE MACRO valid_payments_at(version_no) AS TABLE
    SELECT p.event_id, p.member_id, p.product, p.paid_at, 'PAID' AS status
    FROM payment_fact AS p
    ANTI JOIN (
        SELECT event_id FROM fact_void WHERE batch_no <= version_no
    ) AS v USING (event_id)
    WHERE p.batch_no <= version_no;

-- Append corrections; never edit the baseline members table after the first seal.
CREATE TABLE signup_change (
    member_id VARCHAR NOT NULL CHECK (length(trim(member_id)) > 0),
    signup_day DATE NOT NULL,
    batch_no BIGINT NOT NULL REFERENCES sealed_batch(batch_no),
    PRIMARY KEY (batch_no, member_id)
);

-- A correction may move a signup in either direction. Order by knowledge, not date.
CREATE MACRO members_at(version_no) AS TABLE
    SELECT member_id, signup_day
    FROM (
        SELECT member_id, signup_day, 0 AS batch_no FROM main.members
        UNION ALL
        SELECT member_id, signup_day, batch_no FROM signup_change WHERE batch_no <= version_no
    ) AS known
    QUALIFY row_number() OVER (PARTITION BY member_id ORDER BY batch_no DESC) = 1;
