"""Transactional edit notification. One relay, one business intent per shipment."""
import json

from check import prepare, replace_destination
from verify import execute as sql

SUBJECT = "shipments.destination.edited"


def edit_and_queue(db, shipment, member, expected, address, *, after_enqueue=lambda: None):
    def enqueue():
        sql(db, "INSERT INTO destination_wakeup(shipment_id,revision) VALUES (%s,%s)",
            (shipment, expected + 1))
        after_enqueue()

    return replace_destination(db, shipment, member, expected, address, staged=enqueue)


def pending(db):
    return sql(db, """SELECT shipment_id,revision FROM destination_wakeup
                      WHERE sent=FALSE ORDER BY shipment_id,revision LIMIT 1""")


def body(shipment, revision):
    return json.dumps(dict(shipment=shipment, revision=revision), separators=(",", ":")).encode()


async def relay_one(db, js, *, after_puback=lambda: None):
    """No MySQL transaction held during Broker I/O. Do not run multiple relays in this example."""
    queued = pending(db)
    if not queued:
        return None
    shipment, revision = queued[0]
    ack = await js.publish(SUBJECT, body(shipment, revision))
    after_puback()
    sql(db, "UPDATE destination_wakeup SET sent=TRUE WHERE shipment_id=%s AND revision=%s",
        (shipment, revision))
    return ack.seq


def consume(db, payload, *, before_commit=None):
    event = json.loads(payload)
    if not isinstance(event, dict) or event.keys() != {"shipment", "revision"}:
        raise ValueError("invalid wakeup")
    shipment, revision = event["shipment"], event["revision"]
    if type(shipment) is not int or type(revision) is not int or min(shipment, revision) <= 0:
        raise ValueError("invalid wakeup identity")
    return prepare(db, shipment, revision, f"s:{shipment}:r:{revision}".encode(), staged=before_commit)
