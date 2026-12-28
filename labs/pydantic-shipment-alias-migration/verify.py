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


class DuplicateField(ValueError):
    pass


def unique_fields(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise DuplicateField("duplicate notification field")
        result[name] = value
    return result


def canonical(payload):
    if isinstance(payload, bytes):
        payload = payload.decode("utf-8")
    if not isinstance(payload, str):
        raise TypeError("raw notification JSON required")
    data = json.loads(payload, object_pairs_hook=unique_fields)
    return Notice.model_validate(data).model_dump(mode="json", by_alias=True)


class AliasTest(unittest.TestCase):
    def test_legacy_new_and_equal_dual_write_use_same_canonical_id(self):
        for message in (
            '{"shipment_id":"000123","status":"ACCEPTED"}',
            '{"shipmentId":"000123","status":"ACCEPTED"}',
            '{"shipment_id":"000123","shipmentId":"000123","status":"ACCEPTED"}',
        ):
            with self.subTest(message=message):
                self.assertEqual(canonical(message), {"shipmentId": "000123", "status": "ACCEPTED"})

    def test_duplicate_keys_cannot_hide_an_alias_conflict(self):
        for message in (
            '{"shipmentId":"000123","shipmentId":"000124","status":"ACCEPTED"}',
            '{"shipment_id":"000123","shipment_id":"000123","status":"ACCEPTED"}',
            '{"shipment_id":"000123","shipmentId":"000124","shipmentId":"000123","status":"ACCEPTED"}',
            r'{"shipmentId":"000123","shipment\u0049d":"000124","status":"ACCEPTED"}',
            '{"shipmentId":"000123","status":"ACCEPTED","status":"FAILED"}',
        ):
            with self.subTest(message=message), self.assertRaises(DuplicateField):
                canonical(message.encode("utf-8"))

    def test_reject_preparsed_input_and_recover_with_corrected_raw_notice(self):
        corrected = {"shipmentId": "000123", "status": "ACCEPTED"}
        with self.assertRaises(TypeError):
            canonical(corrected)
        with self.assertRaises(json.JSONDecodeError):
            canonical(b'{"shipmentId":')
        with self.assertRaises(UnicodeDecodeError):
            canonical(b"\xff")
        self.assertEqual(canonical(json.dumps(corrected).encode()), corrected)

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
