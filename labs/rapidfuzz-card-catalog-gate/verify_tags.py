"""A side export may repeat a sale with two individually valid card identities."""
import sys

from verify import CATALOG, FAMILY, TITLE, check
from verify_page import fetch, stage_sales, stage_tag_rows


def verify(binary):
    items = [dict(ID=event, Price=price, EffectiveDate="2026-12-12 00:00:00", Status=status)
             for event, price, status in [("007", "1.2345", 100), ("offer", "9", 200), ("7", "9.8765", 100)]]
    page = fetch(binary, items)
    first = ("007", FAMILY, TITLE, "image", "raw")
    graded = ("7", FAMILY, TITLE, "image", "PSA10")
    raw = (*graded[:-1], "raw")
    for left, right in [(graded, raw), (raw, graded)]:
        records = [first, left, right]
        lost = {event: tuple(tag) for event, *tag in records}
        issues, facts = stage_sales(page, lost, CATALOG)
        check(issues, [])
        check(facts[1][2:4], (right[-1], 98765))
        check(stage_tag_rows(page, records, CATALOG), ([("7", "tag_conflict")], []))
        print(f"CHECK dict_last={right[-1]} amount=98765 strict=tag_conflict facts=0")

    for records in [lost, [first, graded, ("offer", *raw[1:])],
                    [first, graded, ("8", *raw[1:])], [first, (7, *graded[1:])]]:
        try:
            stage_tag_rows(page, records, CATALOG)
        except ValueError:
            continue
        raise AssertionError("accepted incompatible tag batch")

    try:
        stage_tag_rows([*page, page[0]], [first, graded], CATALOG)
    except ValueError as error:
        check(str(error), "duplicate page event")
    else:
        raise AssertionError("accepted repeated page event")
    check(stage_tag_rows(page, [first], CATALOG), ([("7", "unverified")], []))
    for changed in [(graded[0], FAMILY, TITLE + " PSA", "image", "PSA10"),
                    (graded[0], FAMILY, TITLE, "base", "PSA10")]:
        check(stage_tag_rows(page, [first, graded, changed], CATALOG), ([("7", "tag_conflict")], []))
    utc = "2026-12-11T16:00:00Z"
    expected = [("007", "card-image-raw", "raw", 12345, utc),
                ("7", "card-image-psa10", "PSA10", 98765, utc)]
    check(stage_tag_rows(page, [graded, first, graded], CATALOG), ([], expected))
    check(stage_tag_rows(fetch(binary, items), [first, graded], CATALOG), ([], expected))
    def strict(rows, tags):
        return stage_tag_rows(rows, tags, CATALOG, require_final_number=True)

    prefix = TITLE.rsplit(None, 1)[0]
    for title in [prefix + " 266", prefix + " 02660", prefix, "0266", None, prefix + " ０２６６"]:
        bad = (*graded[:2], title, *graded[3:])
        if title == prefix + " 266":
            check(stage_tag_rows(page, [first, bad], CATALOG), ([], expected))
        check(strict(page, [first, bad]), ([("7", "title_number_mismatch")], []))
    check(strict(page, [first, graded, raw]), ([("7", "tag_conflict")], []))
    check(strict(page, [first, graded, graded]), ([], expected))
    check(strict(fetch(binary, items), [graded, first]), ([], expected))
    try:
        stage_tag_rows(page, [first, graded], CATALOG, require_final_number="false")
    except ValueError as exc:
        check(str(exc), "expected boolean title policy")
    else:
        raise AssertionError("ambiguous policy")
    print("CHECK 266 vs 0266: default=2 strict=0 invalid=6 corrected=2 replay=2")
    print("CHECK invalid=4 duplicate_event=blocked missing=blocked title_change=blocked variant_change=blocked")
    print("CHECK corrected=007:raw:12345,7:PSA10:98765 duplicate=same replay=same")


if __name__ == "__main__":
    verify(sys.argv[1])
