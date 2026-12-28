"""Validate the exact serialized warehouse event before handing it to the publisher."""
import json
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

SCHEMA = json.loads(Path(__file__).with_name("warehouse-dispatched.schema.json").read_text())
Draft202012Validator.check_schema(SCHEMA)
VALIDATOR = Draft202012Validator(SCHEMA)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValidationError("duplicate JSON property", validator="uniqueKeys")
        result[key] = value
    return result


def publish_if_valid(payload: str, publish) -> list:
    if not isinstance(payload, str):
        raise TypeError("expected serialized JSON text")
    try:
        event = json.loads(payload, object_pairs_hook=unique_object)
    except ValidationError as error:
        return [error]
    except ValueError:
        return [ValidationError("invalid JSON text", validator="json")]
    errors = list(VALIDATOR.iter_errors(event))
    if not errors:
        publish(payload)
    return errors
