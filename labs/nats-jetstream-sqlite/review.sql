-- Compare the proposed award with both the event binding and the
-- existing award for the requested order. A reused ID may point elsewhere.
SELECT r.event_id, r.reason, r.order_id, r.member_id, r.points,
       e.order_id AS bound_order, e.member_id AS bound_member, e.points AS bound_points,
       a.event_id AS credited_event, a.member_id AS credited_member, a.points AS credited_points
FROM review AS r
LEFT JOIN received AS e ON e.event_id = r.event_id
LEFT JOIN awards AS a ON a.order_id = r.order_id
ORDER BY r.event_id, r.order_id, r.member_id, r.points
