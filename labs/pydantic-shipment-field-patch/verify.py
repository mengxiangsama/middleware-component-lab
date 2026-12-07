from dataclasses import asdict, dataclass, replace
import sys

import pydantic
from pydantic import BaseModel, ConfigDict, ValidationError


class ShipmentUpdate(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    pickup_only: bool = False
    carrier_note: str | None = None


@dataclass(frozen=True)
class Shipment:
    id: str
    units: int
    pickup_only: bool
    carrier_note: str | None


def apply(shipment, json_patch):
    validated = ShipmentUpdate.model_validate_json(json_patch)
    return replace(shipment, **validated.model_dump(exclude_unset=True))


old = Shipment("000042", 7, True, "leave at desk")
assert apply(old, "{}") == old
assert apply(old, '{"pickup_only": false}') == Shipment("000042", 7, False, "leave at desk")
assert apply(old, '{"carrier_note": null}') == Shipment("000042", 7, True, None)
assert apply(old, '{"pickup_only": false, "carrier_note": null}') == Shipment("000042", 7, False, None)
assert replace(old, **ShipmentUpdate().model_dump()) == Shipment("000042", 7, False, None)
assert ShipmentUpdate.model_validate_json('{"pickup_only": false}').model_dump(exclude_defaults=True) == {}
assert ShipmentUpdate.model_validate_json('{"carrier_note": null}').model_dump(exclude_unset=True, exclude_none=True) == {}

for invalid in ('{"pickup_only": "false"}', '{"pickup_only": null}', '{"units": 0}', '{"carrier_note": 3}'):
    try:
        apply(old, invalid)
    except ValidationError:
        assert asdict(old) == {"id": "000042", "units": 7, "pickup_only": True, "carrier_note": "leave at desk"}
    else:
        raise AssertionError(f"invalid patch accepted: {invalid}")
print(f"Python={sys.version.split()[0]} Pydantic={pydantic.__version__}")
print("missing fields preserve shipment; explicit false and explicit null apply")
print("4 malformed patches rejected; shipment 000042 units=7 before/after")
