-- Optional extension to multi_schema.sql in a dedicated trusted schema.
-- Independent, final evidence of stock actually held. Never derive it from
-- damaged reservation rows. All writers lock the order first.
CREATE TABLE hold_receipt (
    order_id text NOT NULL REFERENCES orders,
    line_no int NOT NULL CHECK (line_no > 0),
    sku text COLLATE "C" NOT NULL REFERENCES inventory,
    units int NOT NULL CHECK (units > 0),
    PRIMARY KEY (order_id, line_no)
);

-- A trusted release writer locks the pending order first, then records
-- the release and credits inventory in the same transaction. Never infer
-- the remainder from this table: even one release requires reconciliation.
CREATE TABLE prior_release (
    release_id text PRIMARY KEY,
    order_id text NOT NULL,
    line_no int NOT NULL,
    units int NOT NULL CHECK (units > 0),
    FOREIGN KEY (order_id, line_no) REFERENCES hold_receipt
);
CREATE INDEX prior_release_order ON prior_release (order_id);

CREATE FUNCTION check_hold_receipt()
RETURNS trigger LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM prior_release WHERE order_id = OLD.id) THEN
        RAISE EXCEPTION 'prior release for order %', OLD.id USING ERRCODE = 'P7501';
    END IF;
    -- A recorded release blocks either terminal transition. The stricter
    -- row comparison below only protects the inventory credit on close.
    IF NEW.status = 'PAID' THEN
        RETURN NEW;
    END IF;
    -- Unique line numbers on both sides: equal counts plus containment
    -- give exact equality, including split lines of the same SKU.
    IF (SELECT count(*) FROM hold_receipt WHERE order_id = OLD.id) <> OLD.expected_lines
       OR (SELECT count(*) FROM reservation WHERE order_id = OLD.id) <> OLD.expected_lines
       OR EXISTS (
           SELECT line_no, sku, units FROM hold_receipt WHERE order_id = OLD.id
           EXCEPT
           SELECT line_no, sku, units FROM reservation WHERE order_id = OLD.id
       ) THEN
        RAISE EXCEPTION 'verify original hold for order %', OLD.id USING ERRCODE = 'P7501';
    END IF;
    RETURN NEW;
END;
$$;

-- Cover the existing close_expired path too, including old scanners.
CREATE TRIGGER check_before_close BEFORE UPDATE OF status ON orders
FOR EACH ROW WHEN (OLD.status = 'PENDING' AND NEW.status = 'CLOSED')
EXECUTE FUNCTION check_hold_receipt();

CREATE TRIGGER check_before_payment BEFORE UPDATE OF status ON orders
FOR EACH ROW WHEN (OLD.status = 'PENDING' AND NEW.status = 'PAID')
EXECUTE FUNCTION check_hold_receipt();

-- Operator-only action after confirming the original hold is still outstanding.
-- A conflict preserves the existing row. Any discrepancy fails the trigger
-- and rolls back this INSERT, the close and all stock changes together.
CREATE FUNCTION restore_and_close(p_order text, p_cutoff timestamptz)
RETURNS boolean LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
    PERFORM 1 FROM orders
    WHERE id = p_order AND status = 'PENDING' AND expires_at <= p_cutoff
    FOR UPDATE;
    IF NOT FOUND THEN
        RETURN false;
    END IF;

    INSERT INTO reservation (order_id, line_no, sku, units)
    SELECT order_id, line_no, sku, units FROM hold_receipt WHERE order_id = p_order
    ON CONFLICT (order_id, line_no) DO NOTHING;
    RETURN close_expired(p_order, p_cutoff);
END;
$$;

REVOKE EXECUTE ON FUNCTION restore_and_close(text, timestamptz) FROM PUBLIC;

-- One row per verified capture. A review row is the durable local work item.
-- Keep the original decision immutable after commit, even after manual processing.
CREATE TABLE payment_decision (
    account text NOT NULL CHECK (account <> ''),
    charge_id text NOT NULL CHECK (charge_id <> ''),
    order_id text NOT NULL REFERENCES orders,
    amount_minor bigint NOT NULL CHECK (amount_minor > 0),
    currency text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    decision text NOT NULL CHECK (decision IN ('review', 'paid')),
    PRIMARY KEY (account, charge_id)
);
