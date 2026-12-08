# Python lru_cache：缓存线程安全不等于同一键只加载一次

## 这个组件在项目中解决什么问题

东仓报价缓存冷启动，两条客服查询同时读 SKU-0042。即使 lru_cache 的内部状态安全，两个调用也都可能看不到首个结果，从而各查一次下游。这里需要相同报价键仅查询一次，东、西仓互不等待，返回时仍各带自己的价格。

## 怎么使用

1. 针对读多写少的本进程报价，按仓库与 SKU 缓存且限制容量。不要只按 SKU，否则不同仓会串价格。把普通查询视为可重复，不把缓存当成扣库存或其他写操作的幂等后盾。
2. 如果当前进程必须合并冷加载，可在进入缓存函数**之前**按仓取锁。在锁里执行完整的带缓存调用，等待者获得锁后会重查缓存，而不是仍执行上次未命中的加载。[示例](verify.py) 固定两个仓各一把锁，避免锁集合无限增长。同一仓不同 SKU 也会排队；生产若需要更细的键级合并，可选带回收的 single-flight 实现，不要让加载函数回调同一把不可重入锁。
3. 用同步屏障并发触发冷查询，核对下游调用次数和价格，不用 sleep 制造偶然重叠。

```sh
python3 -B labs/functools-warehouse-quote-cold-load/verify.py
```

Debian 13 x86_64 / CPython 3.12.16 实测：独立屏障保证两次同键冷加载均进入函数，两边都得 1190 但加载 2 次；在缓存外按仓持锁后只加载 1 次且两边都得 1190；东、西仓的各自加载能同时经过同一个双线程屏障，分别得 1190、1290。下游数据是内存夹具，不证明多进程、跨机器、缓存失效或异常恢复行为。

[Python functools.lru_cache](https://docs.python.org/3.12/library/functools.html#functools.lru_cache) · [CPython 官方实现](https://github.com/python/cpython/blob/3.12/Modules/_functoolsmodule.c)
