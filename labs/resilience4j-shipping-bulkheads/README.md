# Resilience4j + Java 按承运商隔离发货询价并发

## 在项目中解决什么问题

结算服务需要同时查询多个承运商的报价。承运商 A 响应慢时，同一个应用里的其他 A 请求会继续占用线程和连接。将 A、B 分配到不同的信号量隔离舱，可以限制发给每个承运商的并发。A 的额度已满时，业务仍能向 B 询价。[Resilience4j Bulkhead](https://resilience4j.readme.io/docs/bulkhead)

Resilience4j 管理每个承运商的在途调用额度。Java `HttpClient` 复用连接并设置连接、请求超时。结算服务可通过 `BulkheadFullException.getBulkheadName()` 识别当前繁忙的承运商，保留其他报价选项。[BulkheadFullException 源码](https://github.com/resilience4j/resilience4j/blob/v2.4.0/resilience4j-bulkhead/src/main/java/io/github/resilience4j/bulkhead/BulkheadFullException.java)

## 怎么使用

1. 引入 `io.github.resilience4j:resilience4j-bulkhead:2.4.0`。每个应用实例复用一个 `BulkheadRegistry`，用稳定的承运商名称取得 `registry.bulkhead("carrier-a")`、`registry.bulkhead("carrier-b")`。实验给每个承运商设 `maxConcurrentCalls=1`、`maxWaitDuration=Duration.ZERO`，已满的调用立即返回异常。[依赖](pom.xml) · [配置示例](https://resilience4j.readme.io/docs/bulkhead)
2. 把 `HttpClient.send()` 放入对应隔离舱的 `executeCallable()`。业务异常也从包装调用中抛出，调用结束后许可可供下一次使用。[询价客户端](src/main/java/io/github/middlewarelab/bulkhead/ShippingQuotes.java) · [Bulkhead 执行源码](https://github.com/resilience4j/resilience4j/blob/v2.4.0/resilience4j-bulkhead/src/main/java/io/github/resilience4j/bulkhead/Bulkhead.java)
3. 额度保存在这份应用内的 `BulkheadRegistry`。部署多个副本时，各副本各有一份额度。本实验用两份独立的 Registry 模拟两个副本，核对一个副本占满额度时，另一份 Registry 仍能向同一个承运商发出请求。

## 怎么运行和验证

需要 JDK 17 和可下载 Maven 依赖的网络。从仓库根目录执行。[Resilience4j 2.4.0 发布说明](https://github.com/resilience4j/resilience4j/releases/tag/v2.4.0)

```sh
./mvnw -B -ntp -f labs/resilience4j-shipping-bulkheads/pom.xml clean test
```

JUnit 在 `127.0.0.1` 的两个随机端口启动真实 HTTP 端点。锁存器暂停 A 的首个响应，通过隔离舱的剩余额度和下游收到的请求数核对以下结果。[集成测试](src/test/java/io/github/middlewarelab/bulkhead/ShippingQuotesTest.java)

| 观察点 | 实测结果 |
| --- | --- |
| A 的首个请求占用许可，再从原应用调用 A | 抛出 `BulkheadFullException`，名称 `carrier-a`。A 的 HTTP 请求数仍为 1。 |
| A 的首个请求继续等待，原应用调用 B | B 返回 `CNY 22.00`，A 的额度继续为 0。 |
| 用另一份 Registry 调用同一个 A | 得到 `CNY 18.50`，A 的 HTTP 请求数变成 2，原应用的 A 额度仍为 0。 |
| 放行原来的 A 请求 | 返回 `CNY 18.50`，原应用的 A 额度恢复到 1。 |
| A 返回 HTTP 503，随后恢复 | 调用方收到带 HTTP 503 的 `IOException`，额度恢复到 1。A 的下一次请求成功，本轮共收到 4 个 HTTP 请求。 |

2026-12-03 在 macOS 26.5 ARM64、JDK 17.0.16 和 Resilience4j 2.4.0 上实测，以上断言全部通过。
