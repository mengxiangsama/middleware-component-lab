CREATE TEMPORARY TABLE before_replay AS
SELECT shipment_id, source_no FROM shipments;

SET @last_initial_audit = (SELECT MAX(event_id) FROM shipment_audit);

REPLACE INTO shipments (source_no, freight_cents)
VALUES ('replace-101', 1200);

INSERT INTO shipments (source_no, freight_cents)
VALUES ('upsert-101', 1200) AS incoming
ON DUPLICATE KEY UPDATE freight_cents = incoming.freight_cents;

SELECT current_row.source_no,
       IF(current_row.shipment_id = original.shipment_id, 'kept', 'changed') AS primary_key,
       current_row.freight_cents,
       current_row.operator_note,
       GROUP_CONCAT(
           CONCAT(audit.action_name, ':',
                  IF(audit.shipment_id = original.shipment_id, 'old', 'new'))
           ORDER BY audit.event_id SEPARATOR ','
       ) AS replay_events,
       COALESCE(receipt.receipt_no, '-') AS original_receipt
FROM shipments AS current_row
JOIN before_replay AS original ON original.source_no = current_row.source_no
JOIN shipment_audit AS audit ON audit.source_no = current_row.source_no
LEFT JOIN shipment_receipts AS receipt ON receipt.shipment_id = original.shipment_id
WHERE audit.event_id > @last_initial_audit
GROUP BY current_row.source_no, current_row.shipment_id, original.shipment_id,
         current_row.freight_cents, current_row.operator_note, receipt.receipt_no
ORDER BY current_row.source_no;
