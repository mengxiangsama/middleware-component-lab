SET @pending_fee = '{"shipmentId":"shipment-104","fees":[
    {"code":"freight","amount":{"state":"pending"}}
]}';

SELECT JSON_VALID(@pending_fee);

SELECT fee.fee_amount
FROM JSON_TABLE(@pending_fee, '$.fees[*]' COLUMNS (
    fee_amount DECIMAL(12, 2) PATH '$.amount' ERROR ON EMPTY ERROR ON ERROR
)) AS fee;
