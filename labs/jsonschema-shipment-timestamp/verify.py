from importlib.metadata import version
import json
from pathlib import Path
import sys

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import FormatError

schema = json.loads(Path(__file__).with_name("scan.schema.json").read_text())
checker = FormatChecker()
valid = {"tracking": "000021", "scannedAt": "2026-12-07T18:30:00+08:00"}
malformed = {**valid, "scannedAt": "2026-12-07 18:30:00"}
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


assert admit(valid) == []
for value in ("2026-12-07T18:30:00", "2026-02-30T18:30:00Z",
              "2026-12-07T18:30:00+24:00"):
    assert admit({**valid, "scannedAt": value}) == [("format", ["scannedAt"])]
assert admit({**valid, "scannedAt": 1796658600}) == [("type", ["scannedAt"])]
assert queue == [valid]
print(f"jsonschema {version('jsonschema')}, RFC 3339 validator {version('rfc3339-validator')}")
print("default accepts malformed input; verified checker rejects 3 bad timestamps and 1 wrong type")
print("queue=1 tracking=000021 timestamp=2026-12-07T18:30:00+08:00")
