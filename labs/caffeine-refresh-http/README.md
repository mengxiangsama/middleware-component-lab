# Caffeine + HTTP 热点商品异步刷新与硬过期

## 在项目中解决什么问题

商品详情页需要展示发货预计小时数，活动流量集中到同一个 SKU，回源接口有时响应较慢。用 Caffeine `LoadingCache` 保存预计时间，在值已写入 5 秒后由下一次查询触发异步更新。更新期间继续展示上一版，避免这一批查询一起等待回源。值写入 20 秒后硬过期，详情页可以根据回源失败决定是否暂时隐藏预计时间。此方式适用于接受短时旧值的展示数据。创建订单时需要校验最新发货承诺的业务应直接调用履约服务。

`商品详情 → LoadingCache → Java HttpClient → 发货预计时间服务`

## 怎么使用

1. 在 Java 项目中加入 `com.github.ben-manes.caffeine:caffeine:3.3.1`。按 SKU 创建 `LoadingCache`，首次读取时由 loader 请求 `GET /delivery-eta/{sku}`。示例的后端返回正整数小时数，对应的 HTTP 客户端复用连接并配置超时。[示例代码](src/main/java/io/github/mengxiangsama/caffeine/DeliveryEtaCache.java) · [LoadingCache](https://github.com/ben-manes/caffeine/wiki/Population#loading)
2. 设置 `.refreshAfterWrite(Duration.ofSeconds(5))`、`.expireAfterWrite(Duration.ofSeconds(20))`。给异步刷新指定应用管理的执行器，正式运行使用 `Ticker.systemTicker()`。一次成功的写入重新开始计算时限，失败的刷新保留旧值直到该期限，后续查询仍可能再次触发刷新。[异步刷新](https://github.com/ben-manes/caffeine/wiki/Refresh) · [时间淘汰](https://github.com/ben-manes/caffeine/wiki/Eviction#time-based)
3. 业务通过 `cache.get(sku)` 读值。达到硬过期后，读取同步加载新值。例中的回源 503 会通过 `CompletionException` 传到调用方，应用在这一层决定如何展示不可用。使用 `.recordStats()` 后可监控加载失败数，并对照下游请求量。[缓存统计](https://github.com/ben-manes/caffeine/wiki/Statistics)

同一份 `LoadingCache` 中，相同的 key 可共享一次在途刷新。多个应用副本各自保存缓存和发起刷新。多 key 或多副本同时硬过期时，下游仍会受到集中回源的流量，可在下游设置限流预算，并让不同键的过期策略适当错开。需要在商品变更后主动清理多个实例缓存时，可参考[事务提交后失效与 Redis 通知](../spring-cache-caffeine/README.md#多实例改价通知与回源合并)。

## 怎么运行和验证

准备 JDK 17 和可下载 Maven 依赖的网络。在仓库根目录执行。

```sh
./mvnw -B -ntp -f labs/caffeine-refresh-http/pom.xml test
```

JUnit 启动真实 HTTP 后端，监听 `127.0.0.1` 随机端口。使用可控 `Ticker` 推进缓存时间，用锁存器暂停 HTTP 响应，避免等真实的 5 秒或 20 秒。测试结束后关闭后端和线程池。

| 阶段 | 实测 GET 累计次数 | 调用结果 |
| --- | ---: | --- |
| 首次读取 | 1 | 取得 48 小时。 |
| 达到刷新时间，后端挂起 | 2 | 24 个并发读均收到旧值 48 小时，后端只收到一次刷新请求。 |
| 刷新成功 | 2 | 随后的读取命中已更新的 72 小时。 |
| 下一次刷新返回 HTTP 503 | 3 | 缓存保留 72 小时，加载失败计数增加。日志中的刷新异常是实验预期。 |
| 距上次成功写入 21 秒，距失败仅 15 秒 | 4 | 已达到 20 秒硬过期。新查询重新调用后端并接到 HTTP 503。 |
| 后端恢复 | 5 | 下一次查询重新取得 96 小时，随后读取命中缓存。 |

用两个独立的 `LoadingCache` 模拟两个应用副本，分别使用自己的刷新线程，共享同一个 HTTP 后端。每份缓存各收到 12 个并发读，刷新期间都返回旧值 48 小时。后端实收两次刷新请求，每份缓存各一次。放行响应后，两份缓存都更新到 72 小时。

2026-12-03 在 macOS 26.5 ARM64、JDK 17.0.16 上使用 Caffeine 3.3.1 验证，JUnit 2 项通过。[Caffeine 3.3.1 发行说明](https://github.com/ben-manes/caffeine/releases/tag/v3.3.1) · [测试代码](src/test/java/io/github/mengxiangsama/caffeine/DeliveryEtaCacheTest.java)
