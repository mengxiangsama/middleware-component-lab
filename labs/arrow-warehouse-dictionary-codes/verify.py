from collections import defaultdict
import sys

import pyarrow as pa
import pyarrow.compute as pc


def batch(dictionary, cents):
    codes = pa.array([0, 1], type=pa.int8())
    warehouses = pa.DictionaryArray.from_arrays(codes, pa.array(dictionary))
    return pa.table({"warehouse": warehouses, "cents": pa.array(cents, type=pa.int64())})


table = pa.concat_tables([batch(["east", "west"], [1190, 2600]),
                          batch(["west", "east"], [700, 500])])
warehouses = table["warehouse"]
cents = table["cents"].to_pylist()


def sums(keys):
    result = defaultdict(int)
    for key, amount in zip(keys, cents, strict=True):
        result[key] += amount
    return dict(result)


assert warehouses.num_chunks == 2
assert warehouses.chunk(0).dictionary.to_pylist() == ["east", "west"]
assert warehouses.chunk(1).dictionary.to_pylist() == ["west", "east"]
bad_codes = [n for chunk in warehouses.chunks for n in chunk.indices.to_pylist()]
bad = sums(bad_codes)
assert bad == {0: 1890, 1: 3100}
decoded = pc.cast(warehouses, pa.string())
assert decoded.to_pylist() == ["east", "west", "west", "east"]
assert sums(decoded.to_pylist()) == {"east": 1690, "west": 3300}
merged = warehouses.unify_dictionaries()
dictionary = merged.chunk(0).dictionary.to_pylist()
assert all(chunk.dictionary.to_pylist() == dictionary for chunk in merged.chunks)
good_codes = [n for chunk in merged.chunks for n in chunk.indices.to_pylist()]
normalized = {dictionary[k]: v for k, v in sums(good_codes).items()}
assert normalized == {"east": 1690, "west": 3300}
assert sum(bad.values()) == sum(normalized.values()) == 4990
print(f"Python={sys.version.split()[0]} PyArrow={pa.__version__}")
print(f"rows={table.num_rows} raw={bad} normalized={normalized} total=4990")
