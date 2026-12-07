from importlib.metadata import version

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from google.protobuf.field_mask_pb2 import FieldMask

# Runtime descriptor equivalent to a tiny proto3 Stock message; no global registry.
schema = descriptor_pb2.FileDescriptorProto(name="stock_lab.proto", package="demo", syntax="proto3")
stock = schema.message_type.add(name="Stock")
field = descriptor_pb2.FieldDescriptorProto
stock.field.add(name="sku", number=1, type=field.TYPE_STRING)
stock.field.add(name="units", number=2, type=field.TYPE_INT32)
stock.field.add(name="warehouse_codes", number=3, type=field.TYPE_STRING,
                label=field.LABEL_REPEATED)
pool = descriptor_pool.DescriptorPool()
pool.Add(schema)
Stock = message_factory.GetMessageClass(pool.FindMessageTypeByName("demo.Stock"))
AUTHORIZED = {"units", "warehouse_codes"}


def update(saved, incoming, mask):
    if not mask.paths or not set(mask.paths) <= AUTHORIZED or not mask.IsValidForDescriptor(saved.DESCRIPTOR):
        raise ValueError("empty or unauthorized field mask")
    if "units" in mask.paths and incoming.units < 0:
        raise ValueError("negative units")
    result = Stock()
    result.CopyFrom(saved)
    mask.MergeMessage(incoming, result, replace_repeated_field=True)
    return result


saved = Stock(sku="000021", units=7, warehouse_codes=["east"])
# Proto3 scalar zero may be absent on the wire. The mask, not field presence, authorizes reset.
reset = Stock.FromString(Stock(units=0).SerializeToString())
assert reset.SerializeToString() == b""
cleared = update(saved, reset, FieldMask(paths=["units"]))
assert (cleared.sku, cleared.units, list(cleared.warehouse_codes)) == ("000021", 0, ["east"])

patch = Stock(warehouse_codes=["west"])
mask = FieldMask(paths=["warehouse_codes"])
default = Stock()
default.CopyFrom(saved)
mask.MergeMessage(patch, default)
assert list(default.warehouse_codes) == ["east", "west"]
replaced = update(saved, patch, mask)
assert (replaced.units, list(replaced.warehouse_codes)) == (7, ["west"])
assert not update(saved, Stock(), mask).warehouse_codes

for badmask, payload in (
    ([], Stock()), (["units", "missing_field"], reset), (["sku"], Stock(sku="bad")),
    (["units"], Stock(units=-1)),
):
    try:
        update(saved, payload, FieldMask(paths=badmask))
    except ValueError:
        assert saved == Stock(sku="000021", units=7, warehouse_codes=["east"])
    else:
        raise AssertionError(badmask)

print(f"protobuf {version('protobuf')}: mask resets units 7→0 with no scalar bytes; other fields preserved")
print("default repeated merge leaves east+west; replacement keeps west only, empty mask rejected")
