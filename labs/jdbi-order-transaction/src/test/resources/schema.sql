CREATE TABLE shipment_order (
    order_id VARCHAR(30) PRIMARY KEY,
    warehouse VARCHAR(30) NOT NULL
);

CREATE TABLE shipment_audit (
    request_id VARCHAR(30) NOT NULL,
    order_id VARCHAR(30) NOT NULL REFERENCES shipment_order (order_id),
    event_type VARCHAR(30) NOT NULL,
    CONSTRAINT pk_shipment_audit_request PRIMARY KEY (request_id)
);
