"""Apply one validated, ordered fixture page to the grade report's InnoDB tables."""
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json

SOURCE = b"lab-cn-v1"


class Conflict(ValueError):
    pass


def encode(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def normalize(row, catalog):
    # Trusted, immutable mapping from the source's event key to report identities.
    key = row["ID"]
    if key not in catalog or not key.isascii() or not 1 <= len(key) <= 48:
        raise Conflict("unmapped event")
    sale_id, card_id, grade = catalog[key]
    kind = row["Disposition"]
    units = row["Price"]["Units4"]
    if kind not in ("SALE", "LISTING") or type(units) is not int or not 0 <= units < 10**14:
        raise Conflict("invalid grade event")
    stamp = None
    if kind == "SALE":
        stamp = row["SaleUTC"]
        if units == 0 or not stamp.endswith("Z"):
            raise Conflict("invalid completed sale")
    return key, sale_id, card_id, grade, kind, units, stamp


def register(cur, fact, *, replay):
    key, sale_id, card_id, grade, kind, units, stamp = fact
    identity = SOURCE, key.encode("ascii")
    # Classify a collision before excluding listings. A changed status needs review.
    cur.execute("""SELECT canonical_fact FROM feed_event
                   WHERE source_key=%s AND event_id=%s FOR UPDATE""", identity)
    previous = cur.fetchone()
    payload = encode(fact)
    if previous and previous[0] != payload:
        raise Conflict("changed event")
    if not previous:
        if replay:
            raise Conflict("missing receipt")
        cur.execute("INSERT INTO feed_event VALUES (%s,%s,%s)", (*identity, payload))
    if kind == "LISTING":
        return

    utc = datetime.fromisoformat(stamp[:-1])
    if utc.year < 1000 or utc.microsecond % 1000:
        raise Conflict("unsupported sale time")
    sale = (sale_id, card_id, grade, f"sale-{sale_id}", "LAB", "CNY", utc,
            Decimal(units).scaleb(-4), "COMPLETE")
    if previous:
        cur.execute("""SELECT sale_id,card_id,grade_key,headline,market_key,currency,sale_utc,price,status
                       FROM card_sale WHERE sale_id=%s FOR UPDATE""", (sale_id,))
        if cur.fetchone() != sale:
            raise Conflict("stored sale differs")
    else:
        cur.execute("""INSERT INTO card_sale
                       (sale_id,card_id,grade_key,headline,market_key,currency,sale_utc,price,status)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""", sale)


def apply_page(conn, number, rows, catalog):
    """One dedicated idle connection per writer. Fetch HTTP outside this transaction."""
    if type(number) is not int or number < 1:
        raise Conflict("bad page number")
    facts = [normalize(row, catalog) for row in rows]
    page_hash = sha256(encode(facts)).digest()
    conn.begin()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT last_page,page_hash FROM feed_progress WHERE source_key=%s FOR UPDATE",
                        (SOURCE,))
            state = cur.fetchone()
            if not state or number not in (state[0], state[0] + 1):
                raise Conflict("stale or skipped page")
            replay = number == state[0]
            if replay and page_hash != state[1]:
                raise Conflict("changed page")
            for fact in facts:
                register(cur, fact, replay=replay)
            if not replay:
                cur.execute("UPDATE feed_progress SET last_page=%s,page_hash=%s WHERE source_key=%s",
                            (number, page_hash, SOURCE))
        conn.commit()
        return "REPLAY" if replay else "APPLIED"
    except BaseException:
        conn.rollback()
        raise
