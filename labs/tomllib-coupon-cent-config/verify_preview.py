"""Use real TOML files and pause a preview between two selected lines."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from preview import Preview, parse_rule, threshold_cents


def check(actual, expected):
    if actual != expected:
        raise AssertionError((actual, expected))


def config(revision, minimum, codes):
    return f"[coupon]\nrevision={revision}\nminimum={minimum}\nspus={codes}\n"


def verify(folder):
    path = folder / "coupon.toml"

    def replace(text):
        staged = folder / "new.toml"
        staged.write_text(text, encoding="utf-8")
        staged.replace(path)
        return path

    v1 = config(1, "0.29", '["A"]')
    v2 = config(2, "1.00", '["B"]')
    cart = [("A", 28), ("B", 99)]
    # A broken implementation reopens the file per line, counting both scopes.
    mixed = 0
    for (spu, cents), text in zip(cart, (v1, v2)):
        rule = parse_rule(replace(text).read_text(encoding="utf-8"))
        if spu in rule.spus:
            mixed += cents
    check((mixed, mixed >= rule.minimum), (127, True))
    print("per-line reload: 127/100 YES (incorrect)")

    preview = Preview(replace(v1))
    check(preview.quote(cart), (1, 28, False))
    check(preview.quote([("A", 14), ("A", 15)]), (1, 29, True))
    one = (101, "A", 15)
    check(preview.quote([one[1:]] * 2), (1, 30, True))
    for repeated in (one, (101, "A", 14), (101, "B", 500)):
        try:
            preview.quote_cart([one, repeated])
        except ValueError as exc:
            check(str(exc), "duplicate cart line ID")
        else:
            raise AssertionError(repeated)
    for invalid in (True, 0, -1, "101", None):
        try:
            preview.quote_cart([(invalid, "A", 29)])
        except ValueError as exc:
            check(str(exc), "invalid cart line ID")
        else:
            raise AssertionError(invalid)
    check(preview.quote_cart([one]), (1, 15, False))
    two = [one, (102, "A", 15)]
    check(preview.quote_cart(two), (1, 30, True))
    check(preview.quote_cart(reversed(two)), (1, 30, True))
    print("same ID rejected; corrected 15/29 NO; distinct IDs and replay 30/29 YES")

    # Counterexample: a second read of scope after reload would add B to A.
    first_done, resume = Event(), Event()

    def lines():
        yield (101, *cart[0])
        first_done.set()
        check(resume.wait(5), True)
        yield (102, *cart[1])

    with ThreadPoolExecutor(max_workers=1) as pool:
        ongoing = pool.submit(preview.quote_cart, lines())
        try:
            check(first_done.wait(5), True)
            check(preview.reload(replace(v2)), True)
            check(preview.quote(cart), (2, 99, False))
        finally:
            resume.set()
        check(ongoing.result(timeout=5), (1, 28, False))
    print("cart=127; in-flight v1 eligible=28/29 NO; new v2 eligible=99/100 NO")

    bad = [
        v1, config(2, "1", '["A"]'), config(3, "0.291", '["A"]'),
        config(3, "true", '["B"]'), config(3, "1", "[]"),
        config(3, "1", '["A", "A"]'), config(3, "1", '[" B"]'),
        v2.replace("minimum", "minimumm"), "coupon=1", "[coupon",
        v2 + "global=true", config("true", "1", '["A"]'),
    ]
    for text in bad:
        try:
            preview.reload(replace(text))
        except ValueError:
            check(preview.quote(cart), (2, 99, False))
        else:
            raise AssertionError(text)
    for text in ("coupon=1", "[coupon]\nminimumm=1"):
        try:
            threshold_cents(text)
        except ValueError:
            continue
        raise AssertionError(text)
    path.unlink()
    try:
        preview.reload(path)
    except FileNotFoundError:
        check(preview.quote(cart), (2, 99, False))
    else:
        raise AssertionError("missing file accepted")
    check(preview.reload(replace(config(2, "1", '["B"]'))), False)
    check(preview.reload(replace(config(3, "0.9900", '["B"]'))), True)
    check(preview.quote(cart), (3, 99, True))
    check(preview.quote([("A", 500)]), (3, 0, False))
    print("12 rejected reloads + missing file retained v2; replay unchanged; v3 99/99 YES")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="coupon-preview-") as root:
        verify(Path(root))
