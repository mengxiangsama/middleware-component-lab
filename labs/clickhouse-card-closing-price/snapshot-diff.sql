-- Fixed, independently complete report range in each version.
-- Compare quote identity and status as well as price; a true zero is not NULL.
SELECT coalesce(a.report_day,b.report_day) AS day_key,
       coalesce(a.card_id,b.card_id) AS card_key,
       a.quote_state AS old_state, b.quote_state AS new_state,
       a.price AS old_price, b.price AS new_price,
       a.quote_seq AS old_seq, b.quote_seq AS new_seq
FROM (SELECT * FROM card_closing_snapshot WHERE publication={previous:UInt64}) AS a
FULL OUTER JOIN
     (SELECT * FROM card_closing_snapshot WHERE publication={current:UInt64}) AS b
ON a.report_day=b.report_day AND a.card_id=b.card_id
WHERE isNull(a.card_id) OR isNull(b.card_id)
   OR a.quote_state != b.quote_state
   OR ifNull(toString(a.price),'NULL') != ifNull(toString(b.price),'NULL')
   OR ifNull(toString(a.quote_seq),'NULL') != ifNull(toString(b.quote_seq),'NULL')
   OR ifNull(toString(a.quote_time_utc),'NULL') != ifNull(toString(b.quote_time_utc),'NULL')
ORDER BY day_key,card_key
SETTINGS join_use_nulls=1
