"""Pin the approved alert archive before binding, storing and acknowledging."""
from dataclasses import dataclass
import hashlib
import json
import re

from nats.js.api import AckPolicy, DeliverPolicy

from incident import identity_part
from unidentified import store
from verify_max_deliver import ADVISORY

LABEL = "expiry.archive"


class ArchiveChanged(RuntimeError):
    """Stop intake. Never adopt the live identity on a delivery retry."""


async def describe(nc, name):
    # nats-py 2.13.0 StreamInfo omits the raw creation timestamp.
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
        raise ValueError("invalid archive name")
    reply = await nc.request(f"$JS.API.STREAM.INFO.{name}", b"{}", timeout=2)
    info = json.loads(reply.data)
    config = info.get("config") or {}
    label = (config.get("metadata") or {}).get(LABEL)
    created = info.get("created")
    if (info.get("error") or config.get("name") != name or config.get("subjects") != [ADVISORY]
            or config.get("storage") != "file" or config.get("no_ack") is not True
            or not label or not created):
        raise ArchiveChanged("missing or unexpected advisory archive")
    return label, created


@dataclass(frozen=True)
class ApprovedArchive:
    # Loaded from a trusted deployment record, not inferred from a delivery.
    source: str
    name: str
    label: str
    created: str

    def __post_init__(self):
        for value in (self.source, self.name, self.label, self.created):
            identity_part(value)

    @property
    def durable(self):
        # Do not reuse the old ACK address, even when the label was copied.
        fields = (self.source, self.name, self.label, self.created)
        return "expiry_" + hashlib.sha256(b"\0".join(map(identity_part, fields))).hexdigest()

    async def check(self, nc):
        if await describe(nc, self.name) != (self.label, self.created):
            raise ArchiveChanged("approved archive no longer current")

    async def bind(self, nc):
        await self.check(nc)
        js = nc.jetstream()
        cfg = (await js.consumer_info(self.name, self.durable)).config
        if (cfg.durable_name != self.durable or cfg.deliver_subject or cfg.headers_only
                or cfg.ack_policy != AckPolicy.EXPLICIT or cfg.deliver_policy != DeliverPolicy.ALL
                or cfg.filter_subject or cfg.filter_subjects
                or cfg.max_ack_pending != 1 or cfg.max_deliver != -1):
            raise ArchiveChanged("unexpected review consumer")
        # Bind only. A missing durable is an operator decision, never an auto-create.
        return await js.pull_subscribe_bind(consumer=self.durable, stream=self.name)

    async def handle(self, nc, db, msg):
        await self.check(nc)
        outcome = store(db, self.source, self.name, self.durable, msg,
                        lifetime=(identity_part(self.label), identity_part(self.created)))
        await self.check(nc)
        await msg.ack_sync(timeout=2)
        return outcome
