"""Reproduce ambiguous warehouse dispatch JSON, then verify the exact outbound text."""
import json
from importlib.metadata import version

from jsonschema import Draft202012Validator

from outbound import SCHEMA, publish_if_valid

GOOD = '{"shipmentId":"S-101", "trackingNo":"000423", "warehouseCode":"HZ-01"}'


def verify():
    duplicate = '{"trackingNo":"WRONG",' + GOOD[1:]
    newline = GOOD.replace('HZ-01', r'HZ-01\n')
    old = json.loads(json.dumps(SCHEMA))
    del old["allOf"][1]["properties"]["warehouseCode"]["maxLength"]
    legacy = Draft202012Validator(old)
    assert all(legacy.is_valid(json.loads(text)) for text in (duplicate, newline))
    assert json.loads(duplicate)["trackingNo"] == "000423"
    assert duplicate.count('"trackingNo"') == 2
    print("jsonschema", version("jsonschema"), "legacy accepted=2")

    sent = []
    for raw, reason in [
        (duplicate, "uniqueKeys"),
        (r'{"tracking\u004eo":"000423",' + GOOD[1:], "uniqueKeys"),
        ('{"warehouseCode":"ZZ-99",' + GOOD[1:], "uniqueKeys"),
        ('{"shipmentId":"S-101",' + GOOD[1:], "uniqueKeys"),
        (newline, "maxLength"),
        (GOOD[:-1], "json"),
        (GOOD.replace('"000423"', '423'), "type"),
    ]:
        errors = publish_if_valid(raw, sent.append)
        assert reason in {error.validator for error in errors}
        assert not sent
    print("blocked=7 callbacks=0")
    assert not publish_if_valid(GOOD, sent.append)
    assert sent == [GOOD]
    print("valid callbacks=1 exact text retained trackingNo=000423")

    def failed_publish(_):
        raise OSError("publisher unavailable")

    try:
        publish_if_valid(GOOD, failed_publish)
    except OSError:
        print("publisher failure propagated")
    else:
        raise AssertionError("publisher failure swallowed")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    verify()
