-- An isolated offline database. The initial signup snapshot and reporting rules stay fixed.
CREATE TABLE members (
    member_id VARCHAR PRIMARY KEY CHECK (length(trim(member_id)) > 0),
    signup_day DATE NOT NULL
);

CREATE TABLE sealed_batch (
    batch_no BIGINT PRIMARY KEY CHECK (batch_no > 0),
    available_at TIMESTAMPTZ NOT NULL UNIQUE
);

-- Only normalized, qualified payments, with an ID unique across sources.
CREATE TABLE payment_fact (
    event_id VARCHAR PRIMARY KEY,
    member_id VARCHAR NOT NULL CHECK (length(trim(member_id)) > 0),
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

-- A correction links one surviving payment to a different raw account.
-- Revision zero is the source payment. Later revisions are the batch numbers
-- of the accepted changes, independent of person merges and signup corrections.
CREATE TABLE payment_owner_change (
    event_id VARCHAR NOT NULL REFERENCES payment_fact(event_id),
    expected_member VARCHAR NOT NULL CHECK (length(trim(expected_member)) > 0),
    expected_revision BIGINT NOT NULL,
    new_member VARCHAR NOT NULL CHECK (length(trim(new_member)) > 0),
    batch_no BIGINT NOT NULL REFERENCES sealed_batch(batch_no),
    PRIMARY KEY (batch_no, event_id),
    CHECK (expected_member <> new_member),
    CHECK (expected_revision >= 0 AND expected_revision < batch_no)
);

-- Pick the last correction known at this cutoff, then remove invalid events
-- by their original keys. Never mutate the source or join on a merged person.
CREATE MACRO payment_owners_at(version_no) AS TABLE
    WITH latest_owner AS (
        SELECT event_id, new_member, batch_no
        FROM payment_owner_change WHERE batch_no <= version_no
        QUALIFY row_number() OVER (PARTITION BY event_id ORDER BY batch_no DESC) = 1
    )
    SELECT p.event_id, coalesce(o.new_member, p.member_id) AS member_id,
           coalesce(o.batch_no, 0) AS owner_revision, p.product, p.paid_at
    FROM payment_fact AS p
    LEFT JOIN latest_owner AS o ON o.event_id = p.event_id
    ANTI JOIN fact_void AS v ON v.event_id = p.event_id AND v.batch_no <= version_no
    WHERE p.batch_no <= version_no;

CREATE MACRO valid_payments_at(version_no) AS TABLE
    SELECT event_id, member_id, product, paid_at, 'PAID' AS status
    FROM payment_owners_at(version_no);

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

-- The export supplies approved, direct assignments, not inferred matches.
-- Self-assignment removes a previous merge without rewriting original events.
CREATE TABLE identity_change (
    member_id VARCHAR NOT NULL CHECK (length(trim(member_id)) > 0),
    person_id VARCHAR NOT NULL CHECK (length(trim(person_id)) > 0),
    batch_no BIGINT NOT NULL REFERENCES sealed_batch(batch_no),
    PRIMARY KEY (batch_no, member_id)
);

-- Keep accounts without signup data and accounts with no surviving payment.
CREATE MACRO identities_at(version_no) AS TABLE
    WITH signups AS (SELECT * FROM members_at(version_no)),
    accounts AS (
        SELECT member_id FROM signups
        UNION
        SELECT member_id FROM payment_fact WHERE batch_no <= version_no
    ),
    latest AS (
        SELECT member_id, person_id
        FROM identity_change WHERE batch_no <= version_no
        QUALIFY row_number() OVER (PARTITION BY member_id ORDER BY batch_no DESC) = 1
    )
    SELECT a.member_id, coalesce(l.person_id, a.member_id) AS person_id, s.signup_day
    FROM accounts a
    LEFT JOIN latest l USING (member_id)
    LEFT JOIN signups s USING (member_id);
