"""Check raw outbound counts before fixed-width aggregation."""
from verify import HEADERS, KEYS, LINES, checked_merge, read, rejects


def main():
    headers = read(HEADERS, KEYS + ["shipment_id"])

    def load(first):
        csv = LINES.replace("RED,2", "RED," + first)
        return checked_merge(read(csv, KEYS + ["line_ref", "sku"]), headers)

    limit = 2**63 - 1
    bad = ["-1", "0", "01", "+2", "1e2", "2.0", " 2", "", "２", "2\x00x", str(limit + 1)]
    for value in bad:
        rejects(lambda: load(value), ValueError, "invalid units at record 1")
    rejects(lambda: load(str(limit)), ValueError, "batch units overflow at record 2")
    assert load(str(limit - 2))["units"].sum() == limit
    for _ in range(2):
        corrected = load("2")
        assert corrected["units"].tolist() == [2, 1, 1]
        assert corrected["units"].sum() == 4
    print(f"invalid lines rejected: {len(bad)}; batch overflow rejected at record 2")
    print(f"accepted total: {limit}; corrected twice: 4 units each")


if __name__ == "__main__":
    main()
