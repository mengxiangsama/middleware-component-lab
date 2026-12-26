from importlib.metadata import version
import json
from pathlib import Path
import sys

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import FormatError

schema = json.loads(Path(__file__).with_name("scan.schema.json").read_text())
checker = FormatChecker()
valid = {"tracking": "000021", "scannedAt": "2026-12-07T18:30:00+08:00"}
malformed = {**valid, "scannedAt": "2026-12-07T18:30:00"}
plain = Draft202012Validator(schema)
assert plain.is_valid(malformed), "this probe expects format without validation"
Draft202012Validator.check_schema(schema)

try:
    checker.check(malformed["scannedAt"], "date-time")
except FormatError:
    pass
else:
    assert Draft202012Validator(schema, format_checker=checker).is_valid(malformed)
    print("startup rejected: configured checker silently accepts a known invalid timestamp")
    sys.exit(2)

strict = Draft202012Validator(schema, format_checker=checker)
queue = []


def admit(event):
    errors = [(error.validator, list(error.path)) for error in strict.iter_errors(event)]
    if not errors:
        queue.append(event.copy())  # an in-memory stand-in for admission, not delivery
    return errors


def _unique_fields(pairs):
    fields = {}
    for name, value in pairs:
        if name in fields:
            raise ValueError("duplicate field")
        fields[name] = value
    return fields


def decode_receipt(body: str):
    """Validate one raw receipt before any framework converts it to a mapping."""
    if not isinstance(body, str):
        raise TypeError("expected decoded JSON text")
    return json.loads(body, object_pairs_hook=_unique_fields)


def admit_json(body: str):
    try:
        event = decode_receipt(body)
    except ValueError:
        return [("invalid_json_or_duplicate", [])]
    return admit(event)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    for field in valid:
        for suffix in ("\n", "\r\n", " "):
            errors = admit_json(json.dumps({**valid, field: valid[field] + suffix}))
            assert errors and all(path == [field] for _, path in errors)
    for extra in ('"tracking":"000022"', r'"tr\u0061cking":"000021"',
                  '"scannedAt":"2026-12-07T10:30:00Z"'):
        body = json.dumps(valid)
        for duplicate in ("{" + extra + "," + body[1:], body[:-1] + "," + extra + "}"):
            assert admit_json(duplicate) == [("invalid_json_or_duplicate", [])]
    assert admit_json("{") and admit_json("null")
    assert queue == []
    assert admit_json(json.dumps(valid) + "\n") == []
    print("field whitespace=6 duplicate keys=6 malformed/root=2 blocked; corrected=1")
    for value in ("2026-12-07T18:30:00", "2026-02-30T18:30:00Z",
                  "2026-12-07T18:30:00+24:00"):
        assert admit({**valid, "scannedAt": value}) == [("format", ["scannedAt"])]
    assert admit({**valid, "scannedAt": 1796658600}) == [("type", ["scannedAt"])]
    assert queue == [valid]
    print(f"jsonschema {version('jsonschema')}, RFC 3339 validator {version('rfc3339-validator')}")
    print("default accepts malformed input; verified checker rejects 3 bad timestamps and 1 wrong type")
    print("queue=1 tracking=000021 timestamp=2026-12-07T18:30:00+08:00")
