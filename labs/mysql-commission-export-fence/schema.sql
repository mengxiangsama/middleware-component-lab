CREATE TABLE export_account (
    account_id BIGINT UNSIGNED PRIMARY KEY,
    published_seq BIGINT UNSIGNED NOT NULL DEFAULT 0
) ENGINE=InnoDB;

-- Append-only projection of successful payouts, not a funds transfer table.
CREATE TABLE export_grant (
    account_id BIGINT UNSIGNED NOT NULL,
    published_seq BIGINT UNSIGNED NOT NULL,
    grant_day DATE NOT NULL,
    grant_ref VARBINARY(40) NOT NULL,
    amount_cent BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY(account_id,published_seq),
    UNIQUE(account_id,grant_ref),
    KEY grant_page(account_id,grant_day DESC,grant_ref DESC),
    FOREIGN KEY(account_id) REFERENCES export_account(account_id)
) ENGINE=InnoDB;
