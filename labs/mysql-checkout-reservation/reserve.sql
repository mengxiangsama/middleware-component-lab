UPDATE sku_stock
SET available=available-?
WHERE sku_id=? AND sellable=TRUE AND available>=?;
