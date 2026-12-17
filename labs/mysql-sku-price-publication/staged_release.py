"""Full immutable snapshots for public listing prices, not the checkout writer."""
from hashlib import sha256
import json

from verify import execute, tx


def fingerprint(rows):
    digest = sha256()
    count = 0
    for row in rows:  # protocol: ascending unique SKU, integer minor units or null
        digest.update(json.dumps(row, separators=(",", ":")).encode("ascii") + b"\n")
        count += 1
    return count, digest.digest()


def draft(db, release):
    row = execute(db, """SELECT expected_active,expected_count,expected_sha,state
                         FROM listing_draft WHERE id=%s FOR UPDATE""", (release,))
    if not row:
        raise ValueError("unknown release")
    return row[0]


def stage(db, release, rows):
    with tx(db):
        if draft(db, release)[3] != "BUILDING":
            return "FROZEN"
        for sku, spu, cents in rows:
            old = execute(db, """SELECT spu,cents FROM listing_row
                                 WHERE release_id=%s AND sku=%s FOR UPDATE""", (release, sku))
            if old:
                if old[0] != (spu, cents):
                    raise ValueError("same release and SKU has different content")
            else:
                execute(db, "INSERT INTO listing_row VALUES (%s,%s,%s,%s)", (release, sku, spu, cents))
        return "STAGED"


def seal(db, release):
    with tx(db):
        _, count, sha, state = draft(db, release)
        if state != "BUILDING":
            return "ALREADY_FROZEN"

        def ordered_rows():
            after = 0
            while True:
                page = execute(db, """SELECT sku,spu,cents FROM listing_row
                    WHERE release_id=%s AND sku>%s ORDER BY sku LIMIT 256""", (release, after))
                if not page:
                    break
                yield from page
                after = page[-1][0]

        if fingerprint(ordered_rows()) != (count, sha):
            return "MANIFEST_MISMATCH"
        execute(db, "UPDATE listing_draft SET state='SEALED' WHERE id=%s", (release,))
        return "SEALED"


def publish(db, release, *, before_commit=lambda: None):
    with tx(db):
        expected, _, _, state = draft(db, release)
        if state == "PUBLISHED":
            return "REPLAY"  # does not make an old release active again
        if state != "SEALED":
            return "NOT_SEALED"
        active, = execute(db, "SELECT active FROM listing_pointer WHERE id=1 FOR UPDATE")[0]
        if active != expected or release <= active:
            return "STALE_BASE"
        execute(db, "UPDATE listing_pointer SET active=%s WHERE id=1", (release,))
        execute(db, "UPDATE listing_draft SET state='PUBLISHED' WHERE id=%s", (release,))
        before_commit()
        return "PUBLISHED"


def listing(db):
    # A single consistent read cannot mix the pointer from one release and rows from another.
    return execute(db, """SELECT p.active,r.spu,MIN(r.cents)
      FROM listing_pointer p LEFT JOIN listing_row r ON r.release_id=p.active
      WHERE p.id=1 GROUP BY p.active,r.spu ORDER BY r.spu""")
