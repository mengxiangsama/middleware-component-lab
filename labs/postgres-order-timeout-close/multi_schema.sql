-- Alternative schema for an order with immutable reservation lines.
-- Load into an empty, dedicated schema. The order is the lifecycle owner.
CREATE TABLE inventory (
    sku text COLLATE "C" PRIMARY KEY,
    available int NOT NULL CHECK (available >= 0)
);

CREATE TABLE orders (
    id text PRIMARY KEY,
    status text NOT NULL CHECK (status IN ('PENDING', 'PAID', 'CLOSED')),
    expires_at timestamptz NOT NULL,
    expected_lines int NOT NULL CHECK (expected_lines > 0)
);

CREATE INDEX scan_pending ON orders (expires_at, id) WHERE status = 'PENDING';

CREATE TABLE reservation (
    order_id text NOT NULL REFERENCES orders,
    line_no int NOT NULL CHECK (line_no > 0),
    sku text COLLATE "C" NOT NULL REFERENCES inventory,
    units int NOT NULL CHECK (units > 0),
    PRIMARY KEY (order_id, line_no)
);

-- All writers must lock the order first, then update inventory in C order.
-- Capture the installation schema so an unrelated search_path cannot change the tables.
CREATE FUNCTION close_expired(p_order text, p_cutoff timestamptz)
RETURNS boolean LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
    expected int;
    seen bigint := 0;
    item record;
BEGIN
    UPDATE orders SET status = 'CLOSED'
    WHERE id = p_order AND status = 'PENDING' AND expires_at <= p_cutoff
    RETURNING expected_lines INTO expected;
    IF NOT FOUND THEN
        RETURN false;
    END IF;

    FOR item IN
        SELECT sku, sum(units) AS qty, count(*) AS lines
        FROM reservation WHERE order_id = p_order
        GROUP BY sku ORDER BY sku
    LOOP
        UPDATE inventory SET available = available + item.qty
        WHERE sku = item.sku;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'missing inventory for order %', p_order;
        END IF;
        seen := seen + item.lines;
    END LOOP;
    IF seen <> expected THEN
        RAISE EXCEPTION 'reservation count mismatch for order %', p_order;
    END IF;
    RETURN true;
END;
$$;
