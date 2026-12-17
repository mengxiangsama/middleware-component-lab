-- Fixed policy: main <=24h, approved backup <=48h, both quoted on the same price basis.
WITH
    toDate({report_day:String}) AS day_requested,
    toDateTime64(concat(toString(day_requested + 1), ' 00:00:00'), 3, 'Asia/Shanghai') AS edge,
    toDateTime64({known_before_utc:String}, 3, 'UTC') AS cutoff,
    (SELECT countIf(source='main')>0 FROM intake_seal
     WHERE business_day=day_requested AND known_cutoff=cutoff) AS main_closed,
    (SELECT countIf(source='backup')>0 FROM intake_seal
     WHERE business_day=day_requested AND known_cutoff=cutoff) AS backup_closed
SELECT card_id, quote_state,
       if(quote_state IN ('MAIN','BACKUP'), tupleElement(selected,1), NULL) AS price,
       if(quote_state IN ('MAIN','BACKUP','QUOTE_CONFLICT'), tupleElement(selected,2), NULL) AS quote_time,
       if(quote_state IN ('MAIN','BACKUP','QUOTE_CONFLICT'), tupleElement(selected,3), NULL) AS quote_seq,
       selected_source
FROM
(
    SELECT c.card_id AS card_id,
           multiIf(cutoff < edge OR NOT main_closed, 'PENDING_MAIN_INTAKE',
                   p.n > 0 AND tupleElement(p.latest,4), 'QUOTE_CONFLICT',
                   p.n > 0, 'MAIN',
                   NOT backup_closed, 'PENDING_BACKUP_INTAKE',
                   b.n > 0 AND tupleElement(b.latest,4), 'QUOTE_CONFLICT',
                   b.n > 0, 'BACKUP', 'NO_FRESH_QUOTE') AS quote_state,
           if(p.n>0,p.latest,b.latest) AS selected,
           if(quote_state IN ('MAIN','BACKUP','QUOTE_CONFLICT'),
              if(p.n>0,'main','backup'), NULL) AS selected_source
    FROM cards AS c
    LEFT JOIN
    (
        SELECT card_id,count() AS n,
               argMax(tuple(lo,quote_time,quote_seq,lo!=hi),tuple(quote_time,quote_seq)) AS latest
        FROM
        (
            SELECT card_id,quote_time,quote_seq,min(price) AS lo,max(price) AS hi
            FROM card_source_quotes WHERE source='main' AND quote_time>=edge-INTERVAL 24 HOUR
                AND quote_time<edge AND received_time<cutoff
            GROUP BY card_id,quote_time,quote_seq
        )
        GROUP BY card_id
    ) AS p ON c.card_id=p.card_id
    LEFT JOIN
    (
        SELECT card_id,count() AS n,
               argMax(tuple(lo,quote_time,quote_seq,lo!=hi),tuple(quote_time,quote_seq)) AS latest
        FROM
        (
            SELECT card_id,quote_time,quote_seq,min(price) AS lo,max(price) AS hi
            FROM card_source_quotes WHERE source='backup' AND quote_time>=edge-INTERVAL 48 HOUR
                AND quote_time<edge AND received_time<cutoff
            GROUP BY card_id,quote_time,quote_seq
        )
        GROUP BY card_id
    ) AS b ON c.card_id=b.card_id
)
ORDER BY card_id
SETTINGS join_use_nulls=0
