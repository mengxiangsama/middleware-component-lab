# 承运商询价排队超时后，怎样避免再发请求？

**解决什么业务问题？** 结算页同时查 A、B 两家运费。A 的工作线程正在等上一个请求，当前询价排在队尾。即使页面已收到超时结果，A 仍可能在稍后收到这次过期询价。还要防止 A 只返回响应头和一小段正文，长期占住唯一的工作线程。

**建议怎么使用？** 能接受短暂排队时，在承运商客户端前放独立的有界线程池。入队、出队、等完整响应都用同一个截止时间。无需排队时更适合信号量，参阅[结算页多家询价的方案比较](../../docs/scenarios/carrier-quote-deadline.md)。如果已有 Apache 连接池、同号在 503 后又到一次或出队还在等连接，见[按原截止时间申请连接和读完响应](#apache-transport)。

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

页面只采用有效的报价，失败不能当作零元包邮。默认不开业务层重试。供应商明确允许时可选[只补查一次](#budgeted-retry)。需要重试时先确认只读、仍有剩余时间和额度，沿用原截止时间。收银台提交运单有副作用，应另做查单与幂等。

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

<a id="apache-transport"></a>

## 只提交一次询价，为什么页面超时后承运商还收到第二次？

**解决什么业务问题？** 结算服务查一笔运费，A 第一次返回 503。即使应用只入队一次，HTTP 客户端也可能再发。反过来，一笔迟到请求可能是第一次发送，因为它排完线程队列还在等连接。先按同一询价号核对任务提交数、路由等待数和上游到达记录。

**建议怎么使用？** 已用 Apache HttpClient 5 且每次请求可能占配额时，先关闭自动重试和重定向，明确由谁决定下一次尝试。让各承运商的有界工作队列、共享连接池和完整响应都服从同一次结算的截止时间。代价是本可在第二次成功的 A 会显示暂不可用。只有 B 可以独立承运时才展示 B 的报价，不能把失败当包邮。无需路由连接数控制时可沿用上面的 JDK 实现。

### 接在报价服务的出站客户端

- [POM](pom.xml) 使用 JDK 17 或 21、Resilience4j Bulkhead 2.4.0，Apache 路径另需 `org.apache.httpcomponents.client5:httpclient5:5.6.5`。这里声明为 optional，依赖本模块的应用若使用这一路径需直接引入。仅用原 JDK 构造器的调用方式不变。
- 在应用启动时构建一个 `PoolingHttpClientConnectionManager`，实验用 `setMaxConnTotal(2)`、`setMaxConnPerRoute(1)`。把它传给 [ApacheQuoteTransport](src/main/java/io/github/middlewarelab/threadbulkhead/ApacheQuoteTransport.java)，用 `transport.carrier(poolA, endpointA)` 和 `transport.carrier(poolB, endpointB)` 建两个客户端。端点来自可信配置。两台回环服务端口不同，同一主机端口仅改路径通常还会共用路由。多个慢路由加起来也能占满全局容量。
- 每次结算创建一个 [Deadline，调用 requestAll](src/main/java/io/github/middlewarelab/threadbulkhead/CarrierQuoteClient.java)。与上面的 JDK 版本共用提交、拒绝处理、金额校验和迟到结果检查。成功响应须为非负整数分。每路单独处理结果，保留可选报价。
- 出队后用剩余时间设置申请连接和响应超时，向上取整到正毫秒。两段等待可能叠加，正文持续少量到达也可能一直读不完。另按原截止时间安排一次 `HttpGet.cancel()`，覆盖等连接和收正文，完成后撤销定时器。停机时先停止接单、排空并关闭工作池，再关闭传输对象，最后关闭共享连接池。

### 运行与核对

从仓库根目录运行，完整测试包含原 8 项与 [4 项真实 HTTP 联调](src/test/java/io/github/middlewarelab/threadbulkhead/ApacheQuoteTransportTest.java)。第二条单独复核[原路由连接池](../httpclient5-carrier-route-pool/README.md)，该例已经关闭自动重试。

```sh
./mvnw -B -ntp -f labs/resilience4j-thread-pool-shipments/pom.xml clean verify
./mvnw -B -ntp -f labs/httpclient5-carrier-route-pool/pom.xml clean test
```

2026-12-20，macOS 26.5 arm64、Maven 3.9.11、Apache HttpClient 5.6.5、HttpCore 5.4.4、Resilience4j 2.4.0。OpenJDK 17.0.16、21.0.5 各通过 12 项，17 另复跑。原路由测试在 17 通过。关键输出按场景排列。

```text
CONTROL page=timeout A=[retry, retry] status=503,200 submissions=1
APACHE 503=unavailable hits=1 B=2200 redirect=not-followed next=1850
APACHE queued=1 leaseWait=1 expired=[ahead, queued] A=[hold, next] B=2200 idle=true
APACHE trickle=timeout partial=true next=1850 leased=0 pending=0
```

1. **确认谁在重发**。对照组保留默认重试，底层响应超时 5 秒。A 收到首个 GET 后，才给调用方的 future 副本设 200 毫秒等待并放行 503。副本超时时 A 只收到一次，之后同号再到，底层拿到 200，副本仍超时。此次响应没有 `Retry-After`。该版本默认最多重试一次，默认间隔 1 秒，响应超时短于默认间隔时策略会跳过这类状态码重试。
2. **验证主动关闭重试**。留足 12 秒预算，A 的 503 只到一次，B 给出 2200 分。另发的 302 没有跳转，下一笔 A 返回 1850 分。在临时副本移除 `disableAutomaticRetries()`，本应失败的 A 反而成功，断言如预期失败。
3. **区分排队与等连接**。A 有两个工作线程和一个排队位。`hold` 独占该路由连接，`ahead` 用 1.4 秒预算等连接，`queued` 用 3 秒预算先排队再等连接。B 先报 2200 分。放开 `hold` 前，两笔等待都结束，路由仍租用 1 条、等待已清零。放开后 A 只收到 `hold` 和新单 `next`，最终租用和等待均为零。
4. **核对真正释放**。单工作线程，A 每隔 250 毫秒发一个字节。1.6 秒预算耗尽后核对服务端已写出至少三个字节，下一笔在旧正文未发完时就拿到 1850 分。临时把取消推迟到 20 秒，下一笔等 2 秒仍失败。

只覆盖本机 HTTP/1.1 和合成报价。调用方提前取消在发出前会复核，检查与执行之间有竞争。已经等连接或在途的操作仍依靠原截止定时器，取消尽力而为，无法撤回已经执行或计费的请求。未测 DNS、TLS、代理额外重试、跨机故障、真实配额或收费。确要在业务层重试时，先确认只读、允许重试、还有时间和[共享额度](../../docs/scenarios/quote-request-quota.md)，复用原截止时间。上面的默认客户端不主动补查。已获许可的单 JVM 账号可另选[带额度的补查](#budgeted-retry)。[创建运单结果未知](../../docs/scenarios/carrier-create-unknown.md)需要按原号查单。

官方参考：[默认重试条件](https://github.com/apache/httpcomponents-client/blob/rel/v5.6.5/httpclient5/src/main/java/org/apache/hc/client5/http/impl/DefaultHttpRequestRetryStrategy.java) · [客户端开关](https://hc.apache.org/httpcomponents-client-5.6.x/current/httpclient5/apidocs/org/apache/hc/client5/http/impl/classic/HttpClientBuilder.html) · [请求超时](https://hc.apache.org/httpcomponents-client-5.6.x/current/httpclient5/apidocs/org/apache/hc/client5/http/config/RequestConfig.Builder.html) · [定时取消示例](https://github.com/apache/httpcomponents-client/blob/rel/v5.6.5/httpclient5/src/test/java/org/apache/hc/client5/http/examples/ClientAbortMethod.java) · [Resilience4j 有界池](https://resilience4j.readme.io/docs/bulkhead)。

<a id="budgeted-retry"></a>

## 503 后要不要再问一次运费？

**解决什么业务问题？** 承运商让一秒后重查。第一位顾客等这一秒，第二位顾客应当能先查价。如果第二位用掉最后一个名额，第一位不能凭已扣过的那次再发请求。即使还有额度，顾客离开或剩余时间不够，也应停止。

**建议怎么使用？** 只在供应商允许对同一只读 GET 再试、接受两次计费、一个 JVM 独占该账号令牌桶时启用。默认 [Apache 客户端](#apache-transport)只发一次，适合严格省次数或没有重试约定的接口。跨实例或按整分钟计次看[共享额度](../../docs/scenarios/quote-request-quota.md)。下单、撤单和扣款不走这条路径。

### 从结算入口接入

复用上节的连接管理器、`ApacheQuoteTransport transport` 和每家独立的有界工作池。按 [POM](pom.xml) 引入 Resilience4j Bulkhead 2.4.0、Apache HttpClient 5.6.5 与 `com.bucket4j:bucket4j_jdk17-core:8.23.0`。完整配置、服务器和断言见 [BudgetedQuoteRetryTest](src/test/java/io/github/middlewarelab/threadbulkhead/BudgetedQuoteRetryTest.java)。

```java
// 初始化一次。按可信账号复用桶和策略，示例故意把补充周期拉长。
var timer = new ScheduledThreadPoolExecutor(1);
timer.setRemoveOnCancelPolicy(true);
var account = Bucket.builder().addLimit(limit ->
        limit.capacity(3).refillGreedy(3, Duration.ofHours(1))).build();
var gate = new BudgetedQuoteRetry(transport, account, timer, 1, Duration.ofMillis(1500));
var carrier = gate.carrier(workers, endpoint);

// 每次结算创建一个截止时间，其他承运商也用这一个。
var deadline = new CarrierQuoteClient.Deadline(Duration.ofSeconds(4));
var reply = carrier.quote("S102", deadline);
```

1. [CarrierQuoteClient](src/main/java/io/github/middlewarelab/threadbulkhead/CarrierQuoteClient.java) 让两次尝试共享同一结果和单调时钟截止时间。原 `requestAll` 也能使用这个客户端。顾客退出时调用 `reply.cancel(false)`。停机先停止接单、取消或等完结果，再关闭定时器、工作池、传输和连接管理器。
2. [BudgetedQuoteRetry](src/main/java/io/github/middlewarelab/threadbulkhead/BudgetedQuoteRetry.java) 只对第一次 503 且只有一个 `Retry-After` 的情况考虑补查。本例只认 1–9 位十进制数字且值大于零。HTTP 日期和零秒也可能合法，本策略放弃。缺失、重复、畸形、429、断连和第二次 503 都不再试。剩 4 秒，要求等 3 秒，还要为下一次尝试留 1.5 秒，立即放弃。这个下限按业务设置，不保证 1.5 秒能拿到结果。
3. 退避期间不占工作线程和连接，也不预扣下次额度。示例只允许一笔未结束的补查，新的补查没有空位就保留原失败。唤醒后仍要重新进有界池，队满失败。出队、拿到连接时都复查时间和取消状态。
4. [ApacheQuoteTransport](src/main/java/io/github/middlewarelab/threadbulkhead/ApacheQuoteTransport.java) 关闭自动重试、重定向与认证挑战重发。两个入口都在租到连接后、提交请求前再检查一次。启用策略时，每次放行用同一桶的 `tryConsume(1)`。额度不足可能已经占用过连接，但不发 GET。退避中令牌能被别人拿走，也能重新补足。
5. 失败不退额。最后一次检查与网络写入仍有竞争，扣额后断线也可能没有送达。取消不保证立即释放排队位、终止租用等待或撤回已发请求。页面只采用有效报价，不能把失败算成免运费。多家任选和两仓缺一不可的处理见[场景](../../docs/scenarios/carrier-quote-deadline.md#budgeted-retry)。

### 从仓库根复现

```sh
./mvnw -B -ntp -f labs/resilience4j-thread-pool-shipments/pom.xml clean verify
./mvnw -B -ntp -f labs/bucket4j-http-quota/pom.xml clean test
```

2026-12-20，macOS 26.5 arm64、Maven 3.9.11、OpenJDK 17.0.16 与 21.0.5、HttpCore 5.4.4，其余版本同上。隔离仓库预热后加 `-o`，两个 JDK 各通过 22 项，17 再跑一次。原门店限流 3 项在 17 通过。新增 10 项只用回环 HTTP/1.1 合成报价，服务端按实际收到的询价号记次。核对下列输出，顺序可变。

```text
RETRY recovered=1850 next=1750 hits=[retry, next, retry] wait>=1s permits=0
RETRY lost-race hits=[retry, next] permits=0 second-get=denied
RETRY refill=1/s during-wait=0 recovered=1850 hits=[retry, retry] permits=0
RETRY insufficient=skipped unsupported=7 hits=8 permits=1
RETRY repeated-503 hits=[down, down] permits=1
RETRY backoff-slot=1 overflow=refused cancel=reusable permits=1
RETRY queued=1 time-left<minimum hits=[retry, hold] permits=2
RETRY full-queue=refused hits=[retry, hold, next] permits=1
RETRY lease-wait=1 time-left<minimum hits=[retry, hold] permits=1
RETRY lease-wait=1 cancelled hits=[retry, hold, next] final-permit=next
```

- 一个线程、一条连接，初始 3 个令牌时，等待中另一单先拿到 1750 分，原单至少一秒后补查得 1850 分。改成 2 个令牌，供应商只收到两笔。另设 1 个令牌、每秒补 1 个，退避中余额从零恢复，补查成功。
- 先让 `hold` 独占连接，观察池中已有 1 笔租用等待，再取消补查。放开连接后最后一个令牌可给 `next`。独立临时副本中只撤掉租到连接后的取消检查，实际收到 `[retry, hold, retry]`，新单反被拒。另一个副本忽略扣额失败，2 个令牌发出了 3 笔。对照改动未纳入正式代码。

不覆盖账号跨 JVM、进程重启恢复、真实计费、TLS、多级代理、浏览器断开信号传递或大规模同时重试。升级 HttpClient 时复核拦截器的实际调用位置。

[Retry-After 规范](https://www.rfc-editor.org/rfc/rfc9110.html#section-10.2.3) · [Bucket4j 8.23.0](https://github.com/bucket4j/bucket4j/tree/8.23.0) · [连接取得](https://github.com/apache/httpcomponents-client/blob/rel/v5.6.5/httpclient5/src/main/java/org/apache/hc/client5/http/impl/classic/ConnectExec.java) · [发送前拦截顺序](https://github.com/apache/httpcomponents-client/blob/rel/v5.6.5/httpclient5/src/main/java/org/apache/hc/client5/http/impl/classic/MainClientExec.java) · [Resilience4j 有界池](https://resilience4j.readme.io/docs/bulkhead)
