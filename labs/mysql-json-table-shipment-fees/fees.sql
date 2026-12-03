CREATE TEMPORARY TABLE shipment_webhooks (
    event_id INT PRIMARY KEY,
    payload JSON NOT NULL
);

INSERT INTO shipment_webhooks (event_id, payload) VALUES
    (1, '{"shipmentId":"shipment-101","fees":[
        {"code":"insurance","amount":4.25},
        {"code":"freight","amount":12.30}
    ]}'),
    (2, '{"shipmentId":"shipment-102","fees":[
        {"code":"handling","amount":2.00},
        {"code":"discount","amount":"-0.25"}
    ]}'),
    (3, '{"shipmentId":"shipment-103","fees":[
        {"code":"fuel","amount":1.10},
        {"code":"documentation"},
        {"code":"pickup","amount":null}
    ]}');

CREATE TEMPORARY TABLE shipment_fee_lines AS
SELECT webhook.event_id, fee.shipment_id, fee.fee_position,
       fee.fee_code, fee.fee_amount, fee.amount_present
FROM shipment_webhooks AS webhook
CROSS JOIN JSON_TABLE(webhook.payload, '$' COLUMNS (
    shipment_id VARCHAR(32) PATH '$.shipmentId' ERROR ON EMPTY ERROR ON ERROR,
    NESTED PATH '$.fees[*]' COLUMNS (
        fee_position FOR ORDINALITY,
        fee_code VARCHAR(32) PATH '$.code' ERROR ON EMPTY ERROR ON ERROR,
        fee_amount DECIMAL(12, 2) PATH '$.amount' NULL ON EMPTY ERROR ON ERROR,
        amount_present TINYINT EXISTS PATH '$.amount'
    )
)) AS fee;

SELECT shipment_id, fee_position, fee_code, fee_amount, amount_present
FROM shipment_fee_lines
ORDER BY event_id, fee_position;

SELECT shipment_id,
       CASE WHEN COUNT(fee_amount) = COUNT(*) THEN SUM(fee_amount) END AS fee_total,
       SUM(amount_present = 0) AS missing_fields,
       COUNT(*) - COUNT(fee_amount) AS unresolved_amounts
FROM shipment_fee_lines
GROUP BY shipment_id
ORDER BY shipment_id;
