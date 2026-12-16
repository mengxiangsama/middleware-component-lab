"""Service-side preview/confirmation. Caller authenticates and authorizes the operator."""
from rank_catalog import CatalogRanker


def query(db, sql, args=()):
    with db.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchall()


def capture(db, product_id):
    # A single consistent read captures the title and the rules actually supplied.
    # This autocommit statement finishes before running the classifier.
    rows = query(db, """
        SELECT p.id,p.title,p.rev,c.code,c.rule_rev,c.example_title
        FROM product AS p CROSS JOIN category_rule AS c
        WHERE p.id=%s AND c.active=TRUE ORDER BY c.code
    """, (product_id,))
    if len(rows) < 2:
        return None
    return rows


def stage(db, preview_id, rows):
    if rows is None:
        return "MANUAL_REVIEW"
    product, title, rev = rows[0][:3]
    rules = {code: rule_rev for _, _, _, code, rule_rev, _ in rows}
    ranker = CatalogRanker([(r[3], r[5]) for r in rows])
    decision, candidate, _ = ranker.preview(title)
    if decision != "SUGGEST":
        return decision
    # The ID is an opaque server-issued reference in production. Never accept
    # the expected revisions or candidate category from the confirm request.
    query(db, "INSERT INTO preview VALUES (%s,%s,%s,%s,%s,NULL)",
          (preview_id, product, rev, candidate.category, rules[candidate.category]))
    return candidate.category


def confirm(db, preview_id, *, before_commit=lambda: None):
    db.begin()
    try:
        ref = query(db, """
            SELECT product_id,product_rev,category,rule_rev,approved_rev
            FROM preview WHERE id=%s FOR UPDATE
        """, (preview_id,))
        if not ref:
            db.rollback()
            return "UNKNOWN_PREVIEW", None
        product_id, expected_product, category, expected_rule, receipt = ref[0]
        if receipt is not None:
            db.rollback()
            return "APPROVED", receipt
        product = query(db, "SELECT rev FROM product WHERE id=%s FOR UPDATE", (product_id,))
        target = query(db, "SELECT active,rule_rev FROM category_rule WHERE code=%s FOR UPDATE", (category,))
        if not target or not target[0][0]:
            db.rollback()
            return "CATEGORY_DISABLED", None
        if product != ((expected_product,),) or target[0][1] != expected_rule:
            db.rollback()
            return "STALE_PREVIEW", None
        new_rev = expected_product + 1
        query(db, "UPDATE product SET category=%s,rev=%s WHERE id=%s", (category, new_rev, product_id))
        query(db, "UPDATE preview SET approved_rev=%s WHERE id=%s", (new_rev, preview_id))
        before_commit()
        db.commit()
        return "APPROVED", new_rev
    except BaseException:
        db.rollback()
        raise
