"""Rebuild a report from a closed set of rotated shipment files, without dispatching anything."""
import json
from collections import defaultdict


def reconcile(paths):
    variants = defaultdict(set)
    for path in paths:
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                row = json.loads(line)
                mdc = row["mdc"]
                event, order, version = (mdc.get(k) for k in ("event", "order", "version"))
                if not all(isinstance(x, str) and x.strip() for x in (event, order, version)):
                    raise ValueError("incomplete event identity")
                if not version.isascii() or not version.isdecimal() or version.startswith("0"):
                    raise ValueError("invalid shipment version")
                status = row["kvpList"][0]["status"]
                if (status not in ("PENDING", "SHIPPED") or row["kvpList"] != [{"status": status}]
                        or row["message"] != "shipment {}" or row["arguments"] != [status]
                        or row["formattedMessage"] != "shipment " + status):
                    raise ValueError("inconsistent shipment fields")
                variants[event].add((order, int(version), status))

    accepted, conflicts = {}, {}
    for event, values in sorted(variants.items()):
        if len(values) == 1:
            accepted[event] = next(iter(values))
        else:
            conflicts[event] = sorted(values)
    return accepted, conflicts
