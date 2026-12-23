-- Run against a frozen import batch, not against a live changing table.
-- Window: this source agreement accepts visits from 2020 UTC through 2029 UTC.
-- Check each raw value in its declared unit before multiplying to avoid overflow.
DELETE FROM normalized;
INSERT INTO normalized(event_id, epoch_ms, input_status)
WITH checked AS (
    SELECT r.event_id, r.raw_epoch, c.unit,
           CASE
               WHEN c.unit IS NULL THEN 'unknown-format'
               WHEN r.raw_epoch IS NULL THEN 'missing-time'
               WHEN c.unit = 's' AND r.raw_epoch >= 1577836800
                                 AND r.raw_epoch < 1893456000 THEN 'ok'
               WHEN c.unit = 'ms' AND r.raw_epoch >= 1577836800000
                                  AND r.raw_epoch < 1893456000000 THEN 'ok'
               ELSE 'outside-window'
           END AS input_status
    FROM raw_visit r
    LEFT JOIN format_contract c ON c.source = r.source AND c.format_rev = r.format_rev
)
SELECT event_id,
       CASE WHEN input_status = 'ok' AND unit = 's' THEN raw_epoch * 1000
            WHEN input_status = 'ok' AND unit = 'ms' THEN raw_epoch
            ELSE NULL END,
       input_status
FROM checked;
