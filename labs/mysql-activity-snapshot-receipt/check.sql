-- Run against the isolated fixture after the HTTP checks, before shutdown.
SELECT CONVERT(r.request_key USING ascii) AS request_name,
       r.version IS NOT NULL AS receipt_bound,
       s.version IS NOT NULL AS snapshot_present,
       JSON_LENGTH(s.ordered_ids) AS total,
       CAST(JSON_EXTRACT(s.ordered_ids, '$[0]') AS UNSIGNED) AS first_id
  FROM snapshot_receipt r LEFT JOIN activity_snapshot s ON s.version = r.version
 WHERE r.viewer = 10
   AND r.request_key IN ('dropped', 'empty', 'first', 'resized', 'rolled-back', 'same', 'timeout')
 ORDER BY r.request_key;
