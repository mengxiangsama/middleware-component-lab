INSERT INTO shipments (shipment_id, merchant_id, order_id)
  VALUES (?, ?, ?)
  ON CONFLICT(merchant_id, order_id) WHERE cancelled_at IS NULL DO NOTHING
  RETURNING shipment_id;
