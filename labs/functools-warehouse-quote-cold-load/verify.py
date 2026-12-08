#!/usr/bin/env python3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from threading import Barrier, Lock

calls = Counter()
counter_lock = Lock()
concurrent_naive_loads = Barrier(2)
separate_warehouse_loads = Barrier(2)
stripes = {"east": Lock(), "west": Lock()}

def counted(mode, warehouse, sku):
    with counter_lock:
        calls[mode, warehouse, sku] += 1
    return 1190 if warehouse == "east" else 1290

@lru_cache(maxsize=32)
def naive(warehouse, sku):
    result = counted("naive", warehouse, sku)
    concurrent_naive_loads.wait(timeout=5)
    return result

@lru_cache(maxsize=32)
def cached(warehouse, sku):
    result = counted("guarded", warehouse, sku)
    if sku == "parallel":
        separate_warehouse_loads.wait(timeout=5)
    return result

def quote(warehouse, sku):
    with stripes[warehouse]:
        return cached(warehouse, sku)

def parallel_two(func, first, second):
    start = Barrier(2)
    def request(args):
        start.wait(timeout=5)
        return func(*args)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = (pool.submit(request, args) for args in (first, second))
        return a.result(8), b.result(8)

east = ("east", "SKU-0042")
assert parallel_two(naive, east, east) == (1190, 1190)
assert calls[("naive", *east)] == 2 and naive.cache_info().misses == 2
assert naive(*east) == 1190 and calls[("naive", *east)] == 2
assert parallel_two(quote, east, east) == (1190, 1190)
assert calls[("guarded", *east)] == 1
assert cached.cache_info().hits == 1 and cached.cache_info().misses == 1
assert parallel_two(quote, ("east", "parallel"), ("west", "parallel")) == (1190, 1290)
print("naive_calls=2 guarded_calls=1 both_same_quote=1190 distinct_warehouses=1190/1290 "
      "distinct_warehouse_loads_overlapped=true")
