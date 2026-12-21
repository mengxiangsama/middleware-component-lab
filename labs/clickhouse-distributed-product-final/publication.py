"""Check one frozen shop against an independent, nonempty SKU/version manifest."""
from verify_merge import report_stock
from verify_shards import reconcile


class IncompleteStock(RuntimeError):
    """Do not advance the published report. The caller must check the source and cutoff."""


def stock_for_publication(db, *, shop_id, manifest, history=True):
    """Return the complete total or raise. The caller must also propagate query/transport errors.

    Each manifest entry is (shop_id, sku_id, highest_event_version), including deleted SKUs.
    Both inputs must refer to the same closed batch. Do not derive this list from the query.
    """
    if type(shop_id) is not int or not 0 <= shop_id < 2**64:
        raise ValueError("expected UInt64 shop_id")
    if type(history) is not bool:
        raise ValueError("select history or projection explicitly")
    expected = {}
    for shop, sku, version in manifest:
        if any(type(n) is not int or not 0 <= n < 2**64 for n in (shop, sku, version)):
            raise ValueError("expected UInt64 manifest fields")
        if shop != shop_id or sku in expected:
            raise IncompleteStock("wrong shop or duplicate manifest SKU")
        expected[sku] = version
    if not expected:
        raise IncompleteStock("empty manifest requires independent confirmation")

    records = reconcile(db, shop_id=shop_id, history=history)
    actual = {sku: row[0] for sku, row in records.items()}
    if actual != expected:
        raise IncompleteStock("SKU coverage or latest version differs from the manifest")
    _, total, pending = report_stock(records)
    if pending or total is None:
        raise IncompleteStock("conflicting or invalid latest stock")
    return total
