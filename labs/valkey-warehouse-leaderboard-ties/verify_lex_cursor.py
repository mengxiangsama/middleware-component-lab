"""Exact cursors for one immutable commission-posting index."""
import re
import signal
import sys

from verify import isolated_server

MAX_SEQ = (1 << 64) - 1
MEMBER = re.compile(r"[0-9]{20}:[A-Za-z0-9_-]{1,50}")


def encode(sequence, payout_ref):
    if type(sequence) is not int or not 1 <= sequence <= MAX_SEQ:
        raise ValueError("invalid unsigned sequence")
    member = f"{sequence:020d}:{payout_ref}"
    if not MEMBER.fullmatch(member):
        raise ValueError("invalid payout reference")
    return member


def get_page(cmd, key, after=None, size=2):
    if not 1 <= size <= 100:
        raise ValueError("invalid page size")
    if after is not None and not (MEMBER.fullmatch(after) and 1 <= int(after[:20]) <= MAX_SEQ):
        raise ValueError("invalid cursor")
    ceiling = "+" if after is None else "(" + after
    return cmd("ZRANGE", key, ceiling, "-", "BYLEX", "REV", "LIMIT", "0", str(size))


def refs(members):
    return [member.split(":", 1)[1] for member in members]


def verify(server, cli):
    with isolated_server(server, cli) as cmd:
        n = 2**53
        postings = [(n, "Z-old"), (n + 1, "A-middle"), (n + 2, "C-new")]
        assert cmd("ZADD", "lab:numeric", *(str(cell) for row in postings for cell in row)) == 3
        assert cmd("ZSCORE", "lab:numeric", "Z-old") == cmd("ZSCORE", "lab:numeric", "A-middle")
        assert cmd("ZRANGE", "lab:numeric", "0", "1", "REV") == ["C-new", "Z-old"]
        score = cmd("ZSCORE", "lab:numeric", "Z-old")
        assert cmd("ZRANGE", "lab:numeric", f"({score}", "-inf", "BYSCORE", "REV") == []

        key = "lab:posted:account7:v1"
        assert get_page(cmd, key) == []
        for sequence, payout in postings:
            assert cmd("ZADD", key, "NX", "0", encode(sequence, payout)) == 1
        assert cmd("ZADD", key, "NX", "0", encode(n + 1, "A-middle")) == 0
        first = get_page(cmd, key)
        assert refs(first) == ["C-new", "A-middle"]
        assert cmd("ZADD", key, "NX", "0", encode(n + 3, "D-later")) == 1
        second = get_page(cmd, key, first[-1])
        assert refs(second) == ["Z-old"], second
        assert get_page(cmd, key, second[-1]) == []
        assert refs(get_page(cmd, key)) == ["D-later", "C-new"]
        assert encode(9, "x") < encode(10, "a") < encode(MAX_SEQ, "max")
        assert all(cmd("ZSCORE", key, member) in (0, "0") for member in get_page(cmd, key, size=100))
        print("Numeric ZSET: adjacent sequences share a score; first page C-new/Z-old; A-middle omitted")
        print("Lex ZSET: pages C-new/A-middle then Z-old; redelivery adds 0; D-later appears on refresh")


def interrupted(_sig, _frame):
    raise SystemExit(143)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 3:
        raise SystemExit("usage: python3 -B verify_lex_cursor.py valkey-server valkey-cli")
    signal.signal(signal.SIGTERM, interrupted)
    verify(*sys.argv[1:])
