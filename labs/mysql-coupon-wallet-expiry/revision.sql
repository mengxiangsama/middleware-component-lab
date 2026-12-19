-- Offline installation. Keep the revision row even when a wallet becomes empty.
CREATE TABLE wallet_revision (
    account_id BIGINT PRIMARY KEY,
    revision BIGINT UNSIGNED NOT NULL DEFAULT 0
) ENGINE=InnoDB;

INSERT INTO wallet_revision (account_id)
SELECT DISTINCT account_id FROM coupon_issue;

ALTER TABLE coupon_issue ADD CONSTRAINT wallet_owner
    FOREIGN KEY (account_id) REFERENCES wallet_revision (account_id);

CREATE TRIGGER wallet_insert AFTER INSERT ON coupon_issue FOR EACH ROW
    UPDATE wallet_revision SET revision = revision + 1 WHERE account_id = NEW.account_id;

CREATE TRIGGER wallet_update AFTER UPDATE ON coupon_issue FOR EACH ROW
    UPDATE wallet_revision SET revision = revision + 1 WHERE account_id IN (OLD.account_id, NEW.account_id);

CREATE TRIGGER wallet_delete AFTER DELETE ON coupon_issue FOR EACH ROW
    UPDATE wallet_revision SET revision = revision + 1 WHERE account_id = OLD.account_id;
