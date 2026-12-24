"""Contrast relevance-first and price-first ordering on the same isolated index."""
from verify import expect, main, search, verify, wait_for_task


def verify_price_sort(api):
    verify(api)  # Leaves kb-pro available and kb-compact out of stock.
    path = "/indexes/products/settings"
    previous = api("GET", path)["rankingRules"]
    print("original ranking", previous)
    wait_for_task(api, "PATCH", path, {"sortableAttributes": ["price_cents", "id"]})
    wait_for_task(api, "POST", "/indexes/products/documents", [
        {"id": "kb-budget", "title": "Keyboars Mini", "category": "keyboards",
         "in_stock": True, "price_cents": 3900},
        {"id": "kb-basic", "title": "Keyboard Basic", "category": "keyboards",
         "in_stock": True, "price_cents": 14900},
    ])

    def ordered(direction, **page):
        return search(api, filter='category = "keyboards" AND in_stock = true',
                      sort=[f"price_cents:{direction}", "id:asc"], **page)

    exact = [("kb-basic", 14900), ("kb-pro", 14900)]
    cheaper = [("kb-budget", 3900)]
    expect("default asc", ordered("asc"), exact + cheaper)

    # Keep the rest of this index's rules intact. Only change priority once.
    strict = ["sort"] + [rule for rule in previous if rule != "sort"]
    wait_for_task(api, "PATCH", path, {"rankingRules": strict})
    try:
        expect("price first asc", ordered("asc"), cheaper + exact)
        expect("price first desc", ordered("desc"), exact + cheaper)
        first = ordered("asc", offset=0, limit=2)
        second = ordered("asc", offset=2, limit=2)
        expect("unchanged index pages", first + second, cheaper + exact)
    finally:
        wait_for_task(api, "PATCH", path, {"rankingRules": previous})
    expect("ranking restored", ordered("asc"), exact + cheaper)


if __name__ == "__main__":
    main(exercise=verify_price_sort)
