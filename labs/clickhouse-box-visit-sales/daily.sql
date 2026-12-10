-- A product/day is expected even if neither source has a fact.
-- Parameters use a Beijing half-open date range and one channel.
WITH
    toDateTime({start_day:String}, 'Asia/Shanghai') AS start_at,
    toDateTime({end_day:String}, 'Asia/Shanghai') AS end_at,
    selected_boxes AS (
        SELECT channel, box_id, visit_key, product_id
        FROM box_keys
        WHERE channel = {channel:String}
          AND ({box_id:String} = '' OR box_id = {box_id:String})
    ),
    days AS (
        SELECT addDays(toDate({start_day:String}), toInt32(number)) AS report_day
        FROM numbers(toUInt64(greatest(0, dateDiff('day', toDate({start_day:String}), toDate({end_day:String})))))
    ),
    expected AS (
        SELECT days.report_day AS report_day, selected_boxes.box_id AS box_id
        FROM days CROSS JOIN selected_boxes
    ),
    visit_totals AS (
        SELECT toDate(v.seen_at, 'Asia/Shanghai') AS report_day, b.box_id AS box_id,
               uniqExact(v.event_id) AS pv
        FROM box_visits v INNER JOIN selected_boxes b ON v.channel = b.channel AND v.visit_key = b.visit_key
        WHERE v.channel = {channel:String} AND v.function_id = 501
          AND v.seen_at >= start_at AND v.seen_at < end_at
        GROUP BY report_day, box_id
    ),
    paid_totals AS (
        SELECT toDate(p.paid_at, 'Asia/Shanghai') AS report_day, b.box_id AS box_id,
               sum(p.paid_cent) AS paid_cent
        FROM box_payments p INNER JOIN selected_boxes b ON p.channel = b.channel AND p.product_id = b.product_id
        WHERE p.channel = {channel:String} AND p.status = 'PAID'
          AND p.paid_at >= start_at AND p.paid_at < end_at
        GROUP BY report_day, box_id
    ),
    coverage AS (
        SELECT report_day, box_id, min(complete) AS complete
        FROM box_visit_coverage
        WHERE channel = {channel:String}
          AND report_day >= toDate({start_day:String}) AND report_day < toDate({end_day:String})
        GROUP BY report_day, box_id
    )
SELECT e.report_day AS report_day, e.box_id AS box_id,
       ifNull(q.complete, toUInt8(0)) AS visit_complete,
       if(ifNull(q.complete, toUInt8(0)) = 1, ifNull(v.pv, toUInt64(0)), NULL) AS pv,
       -- This example assumes the separate paid ledger is complete for the scope.
       ifNull(p.paid_cent, toUInt64(0)) AS paid_cent
FROM expected e
LEFT JOIN coverage q ON e.report_day = q.report_day AND e.box_id = q.box_id
LEFT JOIN visit_totals v ON e.report_day = v.report_day AND e.box_id = v.box_id
LEFT JOIN paid_totals p ON e.report_day = p.report_day AND e.box_id = p.box_id
ORDER BY report_day, box_id
SETTINGS join_use_nulls = 1
