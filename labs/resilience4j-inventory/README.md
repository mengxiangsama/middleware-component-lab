# 用 Resilience4j 隔离商品库存查询故障

**解决什么业务问题？** 商品页要区分有货、库存为零、商品不存在和暂时查不到。某个 SKU 已删除，或调用端自己没有空闲名额，都不应让其他健康商品被熔断。

**建议怎么使用？** 给同一库存读源创建一个共享客户端。让本地并发控制先决定能否尝试访问，再由熔断器判断下游是否可用。调用端只对接口明确允许的短暂故障重试。若主要需求是按服务端要求等待，或已有可切换的读副本，先比较[等待预算与主备切换](../../docs/scenarios/inventory-read-availability.md)。 若代理已负责主备切换，使用下方[代理接入方式](#proxy-client)。

<a id="read-isolation"></a>
## 在库存适配器接入

使用 JDK 17+。引入 `io.github.resilience4j` 下的 `resilience4j-bulkhead`、`resilience4j-circuitbreaker` 和 `resilience4j-retry`，统一为 2.3.0。将 [InventoryReader.java](InventoryReader.java) 放到项目的库存客户端包中并补齐包名。示例约定基地址来自可信配置，以 `/` 结束，SKU 为 1 至 64 个 ASCII 字母、数字、下划线或连字符。请按实际接口替换 `fetch` 的响应解析与分类。

```java
// 在服务初始化时创建。在同一读源的不同 SKU 和请求间共享。
InventoryReader inventory = new InventoryReader(stockBaseUri, 8);

// 商品详情请求中读取，只有 QUANTITY 才能取数量。
InventoryReader.Result stock = inventory.read(sku);
String label = switch (stock.status()) {
    case QUANTITY -> stock.quantity() == 0 ? "售罄" : "剩余 " + stock.quantity();
    case NOT_FOUND -> "商品不存在";
    case BUSY, CIRCUIT_OPEN, UNAVAILABLE -> "库存暂不可查";
};
```

8 是接入举例。实验用 1 个许可制造竞争。按下游容量、进程数和调用耗时调整，逐请求新建实例无法共享窗口和名额。不同读源应各自隔离。

1. Retry 在最外层，仅对未带 `Retry-After` 的 503 再尝试，间隔 10 ms，包含首次在内最多三次。遇到 429、带该头的 503、I/O 错误或非法数据就停止重试。真实业务须先确认哪些故障可重试。
2. 每次尝试先进入信号量 Bulkhead，满时不排队，直接返回 `BUSY`。退避期间释放许可。本地拒绝不会增加熔断失败数。若本地满且熔断也已打开，先看到本地繁忙。
3. 内层 CircuitBreaker 只包住 HTTP 访问及响应判定。熔断拒绝返回 `CIRCUIT_OPEN`。约定的 `404` 且正文严格为 `SKU_NOT_FOUND` 才映射成 `NOT_FOUND`，用 `ignoreExceptions` 排除该样本。其他 404 计入故障，防止掩盖路由错误。
4. JDK HttpClient 发只读 GET。只接受 200 和范围为 0 至 2147483647 的十进制整数字符串，不接受前导零、符号或空白。非数量结果的 `quantity` 一律为空。线程中断时恢复中断标记并传播取消。

## 运行和核对

从仓库根目录执行。默认脚本用 curl 从 Maven Central 下载依赖，使用临时目录编译，在 `127.0.0.1` 随机端口启动测试接口，退出时清理。

```sh
sh labs/resilience4j-inventory/verify.sh
```

离线时可将 `RESILIENCE4J_JARS` 设为已有可信依赖目录。需要上面三个模块及 `resilience4j-core` 的 `-2.3.0.jar`，另需 `slf4j-api-1.7.30.jar` 和 `slf4j-nop-1.7.30.jar`。NOP 只供实验使用。应用沿用自己的日志实现。

**2026-12-22 实测**，macOS 26.5 arm64，Microsoft OpenJDK 17.0.16 和 Corretto 21.0.5，Resilience4j 2.3.0。运行[脚本](verify.sh)，核对[回环源站计数、重试事件及熔断状态](InventoryProtectionDemo.java)。两套 JDK 使用本地依赖，并在 JDK 17 上另跑默认下载路径。输出相同。

```text
local busy=2 HTTP_during_hold=1 wrong=OPEN measured=0 after_release=42
missing=2 measured=0 healthy=42 zero=0 retries=0
flaky HTTP=2 result=42 down HTTP=2 blocked=2
probe 503+503=OPEN missing=HALF_OPEN 42=HALF_OPEN 0=CLOSED
unknown_route negative overflow retry_after=UNAVAILABLE HTTP=4 retries=0
mixed reads=1 HTTP=2 retries=1 503+200=CLOSED
```

- `localOverload` 用闩锁让一个 GET 持续占用许可。其间另两次读取先后被本地拒绝，源站仍只收到一个请求。对照组把同一个满载的 Bulkhead 包在另一个熔断器内，两个本地拒绝就让它打开，名额释放后仍拒绝。正确顺序下健康商品读到 42。
- `missingAndZero` 连查两次缺失商品，窗口仍无有效样本，再查分别得到 42 和 0。`badResponses` 另测未知路由、负值、整数溢出及带等待指示的 503，各命中一次。
- `retryAndRecover` 先验 503 后成功。持续 503 时两次失败打开熔断，已安排的第三次尝试及下一笔查询都被拒绝，源站没有新增访问。只推进注入熔断器的时钟 6 秒，越过 5 秒等待期。随后一次读取的两次失败探测使它重开。再次推进后，约定缺失归还半开许可，42、0 两个有效结果让它关闭。
- `mixedProbe` 展示容易误读的阈值。窗口大小和最少样本均为 2，半开允许两次，失败率阈值为 100%。同一次读取的两次尝试就能用完探测名额，503 后 200 的失败率为 50%，因此也会关闭。若一直只查缺失商品，半开可能长期没有足够样本。

同日另用 JDK 17.0.16 把上方接入片段接到临时回环服务，走公开构造器。数量 8、数量 0、约定缺失、429 分别显示“剩余 8”“售罄”“商品不存在”“库存暂不可查”。另送 5 个非法 SKU，均在本地拒绝，总命中仍为 4。此项为独立检查，未包含在脚本输出中。

<a id="proxy-client"></a>
## 上游是有主备切换的 NGINX

直连构造器会重试代理最终返回的无等待头 503。若只允许代理切换一次，改用 `InventoryReader.viaFailoverProxy(stockBaseUri, 8)`。这里 Retry 的 `maxAttempts` 为 1，保留并发许可和熔断。失败样本反映代理最终结果，备用返回成功可能掩盖主站故障。

指定独立的 `NGINX_BIN` 后，从仓库根目录执行 `sh labs/resilience4j-inventory/verify.sh --proxy`。对照[代理配置、版本和实测输出](../nginx-stock-read-fallback/README.md#proxy-budget)和 [Java 状态断言](ProxyReadDemo.java)。若主站的 `Retry-After` 适用于整个服务，先关闭该路径的代理切换，防止等待建议被备用的成功响应覆盖。

## 使用限制与依据

本页直连部分是可重复的只读测试，没有扣减、预留或写入补偿。验收覆盖真实 HTTP 与三个 Resilience4j 模块，源站数据和故障由测试程序提供。时钟推进只验证状态转换，未做真实时长、断网、取消或高负载测试。小窗口用于复现，不能直接照搬到生产。

连接和单次请求分别设置 2 秒超时。上线前还需限定响应体大小、总耗时和总尝试次数，核对底层客户端及代理是否额外重发。此处的并发许可只覆盖当前实例，无法保证集群总量。熔断也不能替代数据时效检查。

- 官方配置与示例见 [Bulkhead](https://resilience4j.readme.io/docs/bulkhead)、[CircuitBreaker](https://resilience4j.readme.io/docs/circuitbreaker)、[Retry](https://resilience4j.readme.io/docs/retry)。
- 对照 2.3.0 的 [状态机](https://raw.githubusercontent.com/resilience4j/resilience4j/v2.3.0/resilience4j-circuitbreaker/src/main/java/io/github/resilience4j/circuitbreaker/internal/CircuitBreakerStateMachine.java)、[忽略异常与半开测试](https://raw.githubusercontent.com/resilience4j/resilience4j/v2.3.0/resilience4j-circuitbreaker/src/test/java/io/github/resilience4j/circuitbreaker/internal/CircuitBreakerStateMachineTest.java)、[并发许可测试](https://raw.githubusercontent.com/resilience4j/resilience4j/v2.3.0/resilience4j-bulkhead/src/test/java/io/github/resilience4j/bulkhead/BulkheadTest.java)和 [Retry 包装实现](https://raw.githubusercontent.com/resilience4j/resilience4j/v2.3.0/resilience4j-retry/src/main/java/io/github/resilience4j/retry/Retry.java)。
