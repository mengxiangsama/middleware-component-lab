"""Check overlapping CSV exports before aggregating shipment units."""
import pandas as pd

from verify import HEADERS, KEYS, LINES, checked_merge, read, rejects


def main():
    lines = read(LINES, KEYS + ["line_ref", "sku"])
    headers = read(HEADERS, KEYS + ["shipment_id"])
    retry = lines.iloc[[0]]
    overlap = pd.concat([lines, retry])
    inflated = overlap.merge(headers, on=KEYS, validate="many_to_one")
    assert inflated["units"].astype("int64").sum() == 6
    for extra in (retry, retry.assign(sku="OTHER"), retry.assign(units=9)):
        batch = pd.concat([lines, extra])
        rejects(lambda: checked_merge(batch, headers), ValueError,
                "duplicate line records: [1, 4]")
    for blank in (pd.NA, "", "  "):
        bad = lines.copy()
        bad.loc[0, "line_ref"] = blank
        rejects(lambda: checked_merge(bad, headers), ValueError, "blank line reference")

    another = retry.assign(order_ref="000124")
    more_headers = headers.iloc[[0]].assign(order_ref="000124", shipment_id="000801-A")
    valid = checked_merge(pd.concat([lines, another]), pd.concat([headers, more_headers]))
    assert valid["units"].sum() == 6 and valid.iloc[-1]["shipment_id"] == "000801-A"
    for _ in range(2):
        clean = checked_merge(lines, headers)
        assert len(clean) == 3 and clean["units"].sum() == 4
    print("unchecked lines: 6 units; replay/SKU/quantity conflicts rejected at [1, 4]")
    print("blank refs rejected; other order accepted; corrected batch twice: 3 lines/4 units each")


if __name__ == "__main__":
    main()
