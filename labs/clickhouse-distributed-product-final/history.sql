-- Install on each shard before ingest. The append-only plain_local is the input.
CREATE MATERIALIZED VIEW product_projection TO product_local AS
SELECT shop_id, sku_id, event_version, stock, deleted FROM plain_local;

-- Install on the coordinator. Do not read the replacing projection to audit ties.
CREATE TABLE products_history AS plain_local
ENGINE = Distributed('fixture', 'default', 'plain_local', sku_id);
