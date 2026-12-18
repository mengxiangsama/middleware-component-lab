# 承运商询价排队超时后，怎样避免再发请求？

**解决什么业务问题？** 结算页同时查 A、B 两家运费。A 的工作线程正在等上一个请求，当前询价排在队尾。即使页面已收到超时结果，A 仍可能在稍后收到这次过期询价。还要防止 A 只返回响应头和一小段正文，长期占住唯一的工作线程。

**建议怎么使用？** 能接受短暂排队时，在承运商客户端前放独立的有界线程池。入队、出队、等完整响应都用同一个截止时间。无需排队时更适合信号量，参阅[结算页多家询价的方案比较](../../docs/scenarios/carrier-quote-deadline.md)。

## 最小接入

使用 JDK 17 或 21 和 [Resilience4j Bulkhead 2.4.0](pom.xml)。以承运商为单位复用 [CarrierQuoteClient](src/main/java/io/github/middlewarelab/threadbulkhead/CarrierQuoteClient.java) 和线程池。HTTP 地址来自可信配置，不带查询串。示例接口接受 `GET /quote?shipment=S102`，成功正文为非负整数分。配置和调用可参照[回环 HTTP 测试](src/test/java/io/github/middlewarelab/threadbulkhead/CarrierQuoteClientTest.java)。

```java
// 应用初始化。两个客户端共享 HTTP 客户端，各自有独立的工作队列。
var cfg = ThreadPoolBulkheadConfig.custom()
        .coreThreadPoolSize(1).maxThreadPoolSize(1).queueCapacity(1).build();
var poolA = ThreadPoolBulkhead.of("carrier-a", cfg);
var poolB = ThreadPoolBulkhead.of("carrier-b", cfg);
var http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
var a = new CarrierQuoteClient(poolA, http, endpointA);
var b = new CarrierQuoteClient(poolB, http, endpointB);

// 同一结算页共用一个截止时间，先发起两路，再分别消费结果。
var cutoff = new CarrierQuoteClient.Deadline(Duration.ofSeconds(2));
var replies = CarrierQuoteClient.requestAll(Map.of("A", a, "B", b), "S102", cutoff);
replies.forEach((carrier, result) -> result.whenComplete((quote, error) -> {
    if (error == null) {
        System.out.println(carrier + " freightCents=" + quote.cents());
    } else {
        System.out.println(carrier + " unavailable");
    }
}));
```

线程和队列各为 1、预算 2 秒只为复现。真实项目按允许等待时间和下游并发设置，避免按用户或运单动态建池。正常停机时关闭各池。页面提前退出要保留各自的返回值并调用 `cancel(false)`。不要在完成回调里执行阻塞业务。

## 为什么要检查三次

1. **提交**。`Deadline` 用 `System.nanoTime()` 计算进程内剩余时间。已经过期直接返回失败。单路 `quote` 在池满时同步抛出 `BulkheadFullException`。`requestAll` 按承运商捕获拒绝，给这一路返回失败的 future，并继续提交其他线路。入队成功时给调用方单独的 future 设置 `orTimeout`，等待时间包含排队。
2. **发送前**。工作线程重新核对剩余时间和调用方是否仍在等待。检查时已超时或已取消则跳过 HTTP。超时不会把排队元素立即删除，它仍占一个槽，出队后才释放。最后一次检查和发包之间存在竞争。
3. **等正文和交付**。把剩余时间传给 `HttpRequest.timeout`。用 `sendAsync` 发起请求，工作线程在 `awaitBody` 里按剩余时间等完整正文。超时或中断后尝试取消 HTTP，返回价格前再检查截止时间。已经发出的 GET 仍可能到达、执行或计费。调用方提前取消只放弃本次结果，不能立即中断正在进行的网络操作。

页面只采用有效的报价，失败不能当作零元包邮。示例没有业务层自动重试。需要重试时先确认只读、仍有剩余时间和额度，沿用原截止时间。收银台提交运单有副作用，应另做查单与幂等。

## 从仓库根目录复现

```sh
./mvnw -B -ntp -f labs/resilience4j-thread-pool-shipments/pom.xml clean verify
```

测试在 `127.0.0.1` 随机端口运行。先用锁存器控制首笔 S101，按服务端收到的运单标识核对，不能只看 future 的结果。[原排队测试](src/test/java/io/github/middlewarelab/threadbulkhead/ShipmentQuoteBulkheadTest.java)保留了[2026-12-03 的验证](https://github.com/mengxiangsama/middleware-component-lab/commit/168dd97c858ad44dddc688fec3df2fe0aea13e8c)。S101 在 `bulkhead-carrier-quotes-1` 上执行，S102 等待，S103 被拒绝一次。释放首笔后按 S101、S102 顺序执行，队列清零。其余 7 项使用真实 HTTP。

| 条件 | 核对结果 |
| --- | --- |
| 对照组只给返回的 future 设置 150 毫秒超时 | S102 已超时，放开 S101 后服务端仍收到 `[S101, S102]` |
| 共享结算截止时间，A 已满，B 可用 | S102 在 B 得到 2200 分，A 的 S102 超时，S103 同步被拒。A 两个任务均结束后队列为 0，下一笔 S104 成功，A 只收到 `[S101, S104]` |
| 排队后及时放行 | S101 和 S102 各抵达一次 |
| 先提交已满的 A，再提交空闲的 B | S103 在 A 被拒，B 仍收到 S103 并给出 2200 分 |
| 同时取消在途 S101 和排队 S102 | A 收到 `[S101]`，两笔结果都保持取消 |
| 首笔等响应头超时，下一笔 HTTP 503，随后恢复 | 依次收到 `[S101, S503, S104]`，最后得到 1850 分 |
| 响应头及正文首字节已到，其余正文停住 | 旧请求仍在服务端等待放行时，下一笔 S104 已成功，输出 `partialBody=timeout recoveredBeforeRelease=S104` |

**2026-12-19 本机验证。** macOS 26.5 arm64、Maven 3.9.11、Resilience4j 2.4.0。在 OpenJDK 17.0.16 上先用同步 `send` 配合请求超时复现正文未收完时的阻塞。调用方 2 秒超时后，下一笔再等 5 秒仍拿不到工作线程。改为按剩余时间等完整正文后，在 OpenJDK 17.0.16 和 21.0.5 上各通过 8 项。场景使用合成运费和本机 HTTP 服务，未测真实承运商、外网故障、多机共享额度、页面渲染和实际收费。

[官方隔离配置](https://resilience4j.readme.io/docs/bulkhead) · [2.4.0 提交任务的实现](https://github.com/resilience4j/resilience4j/blob/v2.4.0/resilience4j-bulkhead/src/main/java/io/github/resilience4j/bulkhead/internal/FixedThreadPoolBulkhead.java) · [JDK 17 CompletableFuture](https://github.com/openjdk/jdk17u/blob/jdk-17.0.16%2B8/src/java.base/share/classes/java/util/concurrent/CompletableFuture.java) · [JDK HTTP 取消语义](https://github.com/openjdk/jdk17u/blob/jdk-17.0.16%2B8/src/java.net.http/share/classes/java/net/http/HttpClient.java)
