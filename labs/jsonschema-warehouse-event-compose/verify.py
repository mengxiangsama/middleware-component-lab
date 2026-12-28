"""Validate the final outbound payload before passing it to a publisher."""
import json
from copy import deepcopy
from unittest import TestCase, main

from jsonschema import Draft202012Validator

from outbound import SCHEMA, publish_if_valid

ORDER = {"shipmentId": "S-101", "trackingNo": "000423", "warehouseCode": "HZ-01"}


class WarehouseContractTest(TestCase):
    def test_base_cannot_forbid_extension(self):
        bad = deepcopy(SCHEMA)
        bad["$defs"]["shipment"]["additionalProperties"] = False
        errors = list(Draft202012Validator(bad).iter_errors(ORDER))
        self.assertTrue(any(e.validator == "additionalProperties" for e in errors))

    def test_explicit_allow_in_base_weakens_outer_filter(self):
        weakened = deepcopy(SCHEMA)
        weakened["$defs"]["shipment"]["additionalProperties"] = True
        self.assertTrue(Draft202012Validator(weakened).is_valid(dict(ORDER, typo=1)))

    def test_composition_accepts_declared_fields_and_preserves_tracking_zeroes(self):
        published = []
        payload = json.dumps(ORDER)
        self.assertEqual(publish_if_valid(payload, published.append), [])
        self.assertEqual(published, [payload])
        self.assertEqual(json.loads(published[0])["trackingNo"], "000423")

    def test_rejections_never_call_publish(self):
        scenarios = (
            ("typo", dict(ORDER, warehosueCode="HZ-02"), "unevaluatedProperties"),
            ("missing warehouse", {k: v for k, v in ORDER.items() if k != "warehouseCode"}, "required"),
            ("bad warehouse", dict(ORDER, warehouseCode="hz-1"), "pattern"),
            ("numeric tracking", dict(ORDER, trackingNo=423), "type"),
        )
        for label, instance, keyword in scenarios:
            with self.subTest(label=label):
                published = []
                errors = publish_if_valid(json.dumps(instance), published.append)
                self.assertIn(keyword, {error.validator for error in errors})
                self.assertEqual(published, [])


if __name__ == "__main__":
    main(verbosity=2)
