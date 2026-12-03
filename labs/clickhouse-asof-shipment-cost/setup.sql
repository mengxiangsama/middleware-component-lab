CREATE TABLE shipments (
    shipment_id String,
    supplier_id String,
    sku String,
    shipped_at DateTime('UTC'),
    quantity UInt32
) ENGINE = Memory;

CREATE TABLE supplier_cost_history (
    supplier_id String,
    sku String,
    effective_at DateTime('UTC'),
    unit_cost Decimal(12, 2)
) ENGINE = Memory;

INSERT INTO shipments VALUES
    ('shipment-101', 'supplier-a', 'sku-a', '2026-04-02 01:10:00', 3),
    ('shipment-102', 'supplier-a', 'sku-a', '2026-04-02 02:00:00', 2),
    ('shipment-103', 'supplier-a', 'sku-a', '2026-04-02 04:59:59', 4),
    ('shipment-104', 'supplier-a', 'sku-a', '2026-04-02 05:10:00', 3),
    ('shipment-105', 'supplier-b', 'sku-a', '2026-04-02 05:10:00', 1),
    ('shipment-106', 'supplier-a', 'sku-b', '2026-04-02 01:10:00', 3);

INSERT INTO supplier_cost_history VALUES
    ('supplier-a', 'sku-a', '2026-04-03 01:00:00', 99.00),
    ('supplier-b', 'sku-a', '2026-04-02 01:00:00', 77.00),
    ('supplier-a', 'sku-a', '2026-04-02 02:00:00', 11.20),
    ('supplier-a', 'sku-a', '2026-04-02 05:00:00', 13.45),
    ('supplier-a', 'sku-b', '2026-04-02 01:00:00', 0.00);
