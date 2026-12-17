CREATE TABLE inventory (
    sku text PRIMARY KEY,
    available int NOT NULL CHECK (available >= 0)
);

CREATE TABLE orders (
    id text PRIMARY KEY,
    status text NOT NULL CHECK (status IN ('PENDING','PAID','CLOSED')),
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    sku text NOT NULL REFERENCES inventory,
    reserved_units int NOT NULL CHECK (reserved_units > 0)
);

CREATE INDEX scan_pending ON orders (expires_at, id) WHERE status = 'PENDING';
