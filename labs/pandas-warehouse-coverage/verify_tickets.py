"""Closed shipment fees with equal row counts but incomplete ticket coverage."""
import pandas as pd

from coverage_report import reconcile_tickets, summarize


def verify():
    roster = ["east", "west", "north"]
    manifest = pd.DataFrame({
        "batch": ["b1"] * 3,
        "ticket": ["001", "1", "3"],
        "warehouse": ["east", "east", "west"],
    })
    raw = manifest.assign(fee_cents=pd.array([100, 250, 0], dtype="Int64"))

    def rejected(reason, data=raw, ledger=manifest):
        try:
            reconcile_tickets(data, ledger, roster, "b1")
        except ValueError as exc:
            assert str(exc) == reason, exc
            return
        raise AssertionError("invalid statement accepted")

    broken = raw.iloc[[0, 0, 2]]
    unsafe, _ = summarize(broken, roster)
    assert len(broken) == len(manifest)
    assert unsafe.loc["east", "status"] == "complete"
    assert unsafe.loc["east", "fee_cents"] == 200
    rejected("missing=1 extra=0", broken)
    print("rows=3 unsafe east=200 complete; missing=1 extra=0 blocked")

    rejected("missing=3 extra=0", raw.iloc[:0])
    rejected("missing=1 extra=1", raw.assign(ticket=["001", "4", "3"]))
    rejected("missing=2 extra=2", raw.assign(warehouse=["west", "east", "east"]))
    rejected("wrong batch", raw.assign(batch="b2"))
    rejected("wrong batch", ledger=manifest.assign(batch="b2"))
    rejected("duplicate manifest ticket", ledger=manifest.iloc[[0, 0, 2]])
    rejected("invalid identity", raw.assign(ticket=[None, "1", "3"]))
    rejected("invalid identity", ledger=manifest.assign(ticket=["001 ", "1", "3"]))
    for amount in (101, None):
        change = raw.iloc[:1].assign(fee_cents=pd.array([amount], dtype="Int64"))
        rejected("conflicting ticket facts", pd.concat([raw, change]))
    print("wrong batch, identity, conflicting fees and warehouse swaps blocked")

    report, unmatched = reconcile_tickets(raw, manifest, roster, "b1")
    assert unmatched.empty
    assert report.loc["east", "fee_cents"] == 350
    assert report.loc["west", "fee_cents"] == 0
    assert report.loc["north", "status"] == "absent"
    replay = raw.iloc[[2, 1, 0, 0]]
    again, _ = reconcile_tickets(replay, manifest.iloc[::-1], roster, "b1")
    pd.testing.assert_frame_equal(report, again)
    partial = raw.assign(fee_cents=pd.array([100, None, 0], dtype="Int64"))
    result, _ = reconcile_tickets(partial, manifest, roster, "b1")
    assert result.loc["east", "status"] == "partial"
    assert pd.isna(result.loc["east", "fee_cents"])
    assert result.loc["east", "known_cents"] == 100
    print("recovered east=350 west=0 north=absent; replay stable; partial east withheld")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    verify()
