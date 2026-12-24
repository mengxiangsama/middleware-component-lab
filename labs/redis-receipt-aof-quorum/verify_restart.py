"""Exercise a new primary directory, two replica configurations, and AOF reload."""
from receipt import confirm, decision
from verify import instance, raw

KEY = "lab:order:42"
BODY = b"accepted:shipment-7"


def equal(actual, expected):
    if actual != expected:
        raise AssertionError((actual, expected))


def read(port):
    return raw(port, "GET", KEY).rstrip("\n").encode()


def verify():
    with instance("orders", "yes") as primary:
        with instance("volatile", "no", primary) as replica:
            result = confirm(primary, "42", BODY, retry=False)
            equal(result, ("created", (1, 0)))
            equal(decision(result), "unconfirmed")
            equal(read(replica), BODY)
            print("PASS created (1, 0), replica readable, not confirmed")
        with instance("durable", "yes", primary) as replica:
            equal(read(replica), BODY)
            replay = confirm(primary, "42", BODY, retry=True)
            equal(replay, ("replayed", (1, 1)))
            equal(decision(replay), "confirmed")
            equal(confirm(primary, "42", b"accepted:shipment-8", retry=True), ("conflict", None))
            equal(confirm(primary, "43", BODY, retry=True), ("missing", None))
            equal(decision(("conflict", None)), "review")
            equal(decision(("missing", None)), "review")
            for port in (primary, replica):
                equal(read(port), BODY)
                equal(raw(port, "DBSIZE").strip(), "1")
            print("PASS replayed (1, 1), conflict and missing blocked, keys=1")
    with instance("orders", "yes", reopen=True) as restarted:
        equal(read(restarted), BODY)
        equal(raw(restarted, "DBSIZE").strip(), "1")
        equal(confirm(restarted, "42", BODY, retry=True, timeout_ms=300),
              ("replayed", (1, 0)))
        print("PASS primary restarted: accepted:shipment-7, no replica (1, 0)")


if __name__ == "__main__":
    verify()
