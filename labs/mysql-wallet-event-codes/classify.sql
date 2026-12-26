-- One database per frozen extract. Only the single publisher writes these tables.
CREATE TABLE wallet_entry (
    id BIGINT PRIMARY KEY, tenant_id BIGINT NOT NULL, account_id BIGINT NOT NULL,
    event_code INTEGER NOT NULL, currency VARCHAR NOT NULL,
    amount_minor BIGINT NOT NULL, booked_remark VARCHAR NOT NULL
);

CREATE TABLE metric_rule (
    tenant_id BIGINT NOT NULL, revision INTEGER NOT NULL CHECK (revision > 0),
    event_code INTEGER NOT NULL, included BOOLEAN NOT NULL,
    PRIMARY KEY (tenant_id, revision, event_code)
);

CREATE MACRO totals(t, a, v) AS TABLE
    SELECT e.currency, CASE WHEN r.included THEN 'included'
                            WHEN NOT r.included THEN 'excluded'
                            ELSE 'review' END AS bucket,
           count(*) AS entries, sum(e.amount_minor) AS minor
      FROM wallet_entry e
      LEFT JOIN metric_rule r
        ON r.tenant_id = e.tenant_id AND r.revision = v AND r.event_code = e.event_code
     WHERE e.tenant_id = t AND e.account_id = a
     GROUP BY 1, 2 ORDER BY 1, 2;
