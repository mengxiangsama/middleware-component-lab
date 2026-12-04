import json
import unittest

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, ValidationError, model_validator


class Notice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    shipment_id: str = Field(min_length=1,
                             validation_alias=AliasChoices("shipment_id", "shipmentId"),
                             serialization_alias="shipmentId")
    status: str

    @model_validator(mode="before")
    @classmethod
    def reconcile_ids(cls, value):
        if not isinstance(value, dict) or not {"shipment_id", "shipmentId"} <= value.keys():
            return value
        snake, camel = value["shipment_id"], value["shipmentId"]
        if not isinstance(snake, str) or not isinstance(camel, str) or snake != camel:
            raise ValueError("conflicting shipment ID aliases")
        normalized = value.copy()
        del normalized["shipmentId"]
        return normalized


def canonical(payload):
    return json.loads(Notice.model_validate_json(payload).model_dump_json(by_alias=True))


class AliasTest(unittest.TestCase):
    def test_legacy_new_and_equal_dual_write_use_same_canonical_id(self):
        for message in (
            '{"shipment_id":"000123","status":"ACCEPTED"}',
            '{"shipmentId":"000123","status":"ACCEPTED"}',
            '{"shipment_id":"000123","shipmentId":"000123","status":"ACCEPTED"}',
        ):
            with self.subTest(message=message):
                self.assertEqual(canonical(message), {"shipmentId": "000123", "status": "ACCEPTED"})

    def test_conflicts_numeric_ids_and_unknown_fields_fail_closed(self):
        with self.assertRaisesRegex(ValidationError, "conflicting shipment ID aliases"):
            canonical('{"shipment_id":"000123","shipmentId":"000124","status":"ACCEPTED"}')
        for message in (
            '{"shipmentId":123,"status":"ACCEPTED"}',
            '{"shipmentId":"000123","status":"ACCEPTED","unexpected":true}',
        ):
            with self.subTest(message=message), self.assertRaises(ValidationError):
                canonical(message)


if __name__ == "__main__":
    unittest.main(verbosity=2)
