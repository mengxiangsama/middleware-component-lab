-- One Beijing report date. Keep earlier quotes; don't include the next midnight.
WITH
    toDate({report_day:String}) AS day_requested,
    toDateTime64(concat(toString(day_requested + 1), ' 00:00:00'), 3, 'Asia/Shanghai') AS next_midnight,
    toDateTime64({known_before_utc:String}, 3, 'UTC') AS known_before
SELECT
    c.card_id,
    day_requested AS report_day,
    multiIf(q.record_count = 0, 'NO_QUOTE',
            tupleElement(q.last_quote, 4), 'QUOTE_CONFLICT',
            toDate(tupleElement(q.last_quote, 2), 'Asia/Shanghai') = day_requested, 'TODAY',
            'CARRIED') AS quote_state,
    if(q.record_count = 0 OR tupleElement(q.last_quote, 4), NULL, tupleElement(q.last_quote, 1)) AS price,
    if(q.record_count = 0, NULL, tupleElement(q.last_quote, 2)) AS quote_time_utc,
    if(q.record_count = 0, NULL, tupleElement(q.last_quote, 3)) AS quote_seq
FROM cards AS c
LEFT JOIN
(
    SELECT card_id,
           count() AS record_count,
           argMax(tuple(min_price, quote_time, quote_seq, min_price != max_price),
                  tuple(quote_time, quote_seq)) AS last_quote
    FROM
    (
        -- Exact repeats collapse; unequal prices on one source key are not a tie-break.
        SELECT card_id, quote_time, quote_seq, min(price) AS min_price, max(price) AS max_price
        FROM card_quotes
        WHERE quote_time < next_midnight AND received_time < known_before
        GROUP BY card_id, quote_time, quote_seq
    )
    GROUP BY card_id
) AS q ON c.card_id = q.card_id
ORDER BY c.card_id
SETTINGS join_use_nulls = 0
