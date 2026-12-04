CREATE TABLE shipments (
  shipment_id INTEGER PRIMARY KEY,
  merchant_id INTEGER NOT NULL,
  order_id INTEGER NOT NULL,
  cancelled_at TEXT
);

CREATE UNIQUE INDEX one_active_shipment
  ON shipments(merchant_id, order_id)
  WHERE cancelled_at IS NULL;
