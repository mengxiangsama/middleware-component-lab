"""Validate warehouse import cardinality before counting units."""
from io import StringIO

import pandas as pd

KEYS = ["carrier", "order_ref"]
LINES = """carrier,order_ref,line_ref,sku,units
A,000123,000123-1,SKU-RED,2
A,000123,000123-2,SKU-BLUE,1
B,000123,000123-1,SKU-YELLOW,1
"""
HEADERS = """carrier,order_ref,shipment_id
A,000123,000800-A
B,000123,000900-B
"""


def read(csv, ids):
    return pd.read_csv(StringIO(csv), engine="python",
                       dtype=dict.fromkeys([*ids, "units"], "string"),
                       keep_default_na=False)


def checked_merge(lines, headers):
    for rows in [lines, headers]:
        keys = rows[KEYS]
        if keys.isna().any().any() or keys.apply(lambda col: col.str.strip().eq("")).any().any():
            raise ValueError("blank join key")
    refs = lines["line_ref"]
    if refs.isna().any() or refs.str.strip().eq("").any():
        raise ValueError("blank line reference")
    duplicates = lines.duplicated(subset=KEYS + ["line_ref"], keep=False)
    if duplicates.any():
        positions = [i for i, duplicate in enumerate(duplicates, 1) if duplicate]
        raise ValueError(f"duplicate line records: {positions}")
    result = lines.merge(headers, on=KEYS, how="left",
                         validate="many_to_one", indicator=True)
    if not result["_merge"].eq("both").all():
        missing = result.loc[result["_merge"].eq("left_only"), "line_ref"].tolist()
        raise ValueError(f"unmatched order lines: {missing}")
    assert len(result) == len(lines)
    # This outbound feed stores both line counts and batch totals as signed BIGINT.
    limit = 2**63 - 1
    counts = []
    total = 0
    for position, token in enumerate(result["units"], 1):
        if (not isinstance(token, str) or not 1 <= len(token) <= 19
                or token.startswith("0") or not token.isascii() or not token.isdecimal()
                or int(token) > limit):
            raise ValueError(f"invalid units at record {position}")
        count = int(token)
        total += count
        if total > limit:
            raise ValueError(f"batch units overflow at record {position}")
        counts.append(count)
    result["units"] = pd.array(counts, dtype="int64")
    return result.drop(columns="_merge")


def rejects(fn, cls, message):
    try:
        fn()
    except cls as err:
        assert message in str(err), err
    else:
        raise AssertionError(f"expected {cls.__name__}")


def main():
    lines = read(LINES, KEYS + ["line_ref", "sku"])
    headers = read(HEADERS, KEYS + ["shipment_id"])
    clean = checked_merge(lines, headers)
    actual = list(clean[["line_ref", "sku", "units", "shipment_id"]]
                  .itertuples(index=False, name=None))
    assert actual == [
        ("000123-1", "SKU-RED", 2, "000800-A"),
        ("000123-2", "SKU-BLUE", 1, "000800-A"),
        ("000123-1", "SKU-YELLOW", 1, "000900-B"),
    ]
    assert clean["units"].sum() == 4

    duplicated = pd.concat([headers, headers.iloc[[0]]], ignore_index=True)
    unchecked = lines.merge(duplicated, on=KEYS, how="left")
    assert len(unchecked) == 5 and unchecked["units"].astype("int64").sum() == 7
    rejects(lambda: checked_merge(lines, duplicated), pd.errors.MergeError, "not unique")
    rejects(lambda: checked_merge(lines, headers.iloc[[0]]), ValueError, "unmatched")
    # pandas null keys can match each other; don't accept this as a valid identity.
    left_null = lines.iloc[[0]].assign(order_ref=pd.NA)
    right_null = headers.iloc[[0]].assign(order_ref=pd.NA)
    assert left_null.merge(right_null, on=KEYS, indicator=True)["_merge"].tolist() == ["both"]
    rejects(lambda: checked_merge(left_null, right_null), ValueError, "blank join key")
    rejects(lambda: checked_merge(lines.assign(order_ref=" "), headers),
            ValueError, "blank join key")
    print(f"pandas {pd.__version__}: accepted 3 lines/4 units; unchecked duplicate yields "
          "5 lines/7 units; duplicate, unmatched, null and blank keys rejected")


if __name__ == "__main__":
    main()
