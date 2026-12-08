UPDATE shipment_outbox
SET sent=TRUE, owner=NULL, lease_until=0
WHERE event_id=%s AND sent=FALSE AND owner=%s AND generation=%s;
