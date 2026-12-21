# 商品页查不到库存时，怎样保护下游并避免误报售罄？

**解决什么业务问题？** 买家查了两个已经删除的商品，随后连有货的商品也读不到库存。另一种情况是一个慢请求占满调用端的并发名额，后来的请求都被本地拒绝。两者都可能让共享熔断器误判库存服务故障。

**建议怎么使用？** 先问清库存接口怎样标识商品不存在、页面能等多久、是否有满足新鲜度要求的备用读源。Java 服务直连单个读源、需要隔离慢请求和持续故障时，推荐在库存客户端复用一套并发控制和熔断状态。只有合法数量 0 才展示零库存。缺少 SKU 要单独处理，暂时不可查就提示稍后重试。

| 选型条件 | 接入点及取舍 |
| --- | --- |
| 商品详情批量访问，慢请求挤占名额或持续 503 | [应用内隔离](#read-isolation)能区分本地繁忙和远端故障。每个进程各自统计，同一读源的 SKU 共用故障窗口。 |
| 主要问题是 429 或 503 明确要求等待，且只需一次重试 | [JDK 等待预算](#read-budget)无需额外库。需要调用方执行等待、核算剩余时间，单独使用没有并发隔离和熔断。 |
| 已有 NGINX 和可信备用实例，需要在主读 503 时继续查询 | [主备有界切换](#read-backup)在代理层生效。增加备用负载，代理本身无法证明库存够新。 |

<a id="read-isolation"></a>
## Java 调用方怎样区分繁忙、缺货与服务故障？

在商品详情服务的库存适配器中复用 [InventoryReader](../../labs/resilience4j-inventory/InventoryReader.java)。每次只读 GET 按 Retry → Bulkhead → CircuitBreaker → HTTP 执行。重试时重新争取并发许可，没拿到就立即结束。下游返回约定的 `404 + SKU_NOT_FOUND` 时，忽略该熔断样本。其他 404 仍可暴露路由故障。

| 业务输入 | 核对结果 |
| --- | --- |
| 一个慢请求占住唯一名额，再查两次 | 两次 `BUSY`，源站仍只收到一个请求。释放后健康查询返回 42。若把本地拒绝也计作下游失败，对照组已打开熔断。 |
| 两次约定的商品不存在，再查有货、零库存商品 | 两次 `NOT_FOUND`，窗口样本为 0。后两次分别得到 42、0。未知路由、负数、溢出均为 `UNAVAILABLE`。 |
| 无等待指示的 503 | 短暂失败可重试到 42。持续失败时两个 503 就能打开示例熔断器，第三次尝试和后续独立查询都返回 `CIRCUIT_OPEN`，不再发 HTTP。 |
| 超过打开等待期，后续读触发半开 | 两次失败重新打开。业务缺失不消耗有效样本。示例阈值为 100%，一次查询重试收到 503 再 200 也能关闭，两个样本可能来自同一笔查询。 |

从仓库根目录运行 `sh labs/resilience4j-inventory/verify.sh`。需要 JDK 17+、curl 和 Maven Central，离线包位置见[依赖、接入代码和实测输出](../../labs/resilience4j-inventory/README.md#read-isolation)。2026-12-22 在 macOS 26.5 arm64 使用 JDK 17.0.16、21.0.5，Resilience4j 2.3.0 三个模块与 JDK HTTP 回环联调。[脚本](../../labs/resilience4j-inventory/verify.sh)运行[服务端计数及状态断言](../../labs/resilience4j-inventory/InventoryProtectionDemo.java)，仅推进注入的熔断时钟。

<a id="read-budget"></a>
## 服务端建议等 30 秒，页面只剩 6 秒怎么办？

页面直接保留暂不可查，不能缩短等待后提前重发。接入 [JDK 决策代码](../../labs/jdk-http-retry-after-budget/Verify.java)，先为下一次请求留出 2 秒，再判断建议时间。应用内隔离示例遇到带 `Retry-After` 的 503 直接停止重试，未接入此等待算法。

运行 `java --add-modules jdk.httpserver labs/jdk-http-retry-after-budget/Verify.java`。2026-12-22 在同一 Mac 用 JDK 21.0.5 复跑[等待预算实验](../../labs/jdk-http-retry-after-budget/README.md)。秒数与绝对日期分别计划等待 2 秒和 3 秒，两次命中后均为 200。超预算、非法头和 POST 均只命中一次。只记录计划等待，未按该时长睡眠。

<a id="read-backup"></a>
## 已有主备读源，怎样限制切换次数？

仅给只读路径设置 `proxy_next_upstream http_503` 等允许切换的条件及 `proxy_next_upstream_tries 2`，后者包含首访。按[依赖及配置](../../labs/nginx-stock-read-fallback/README.md)在 Linux 运行 [sh labs/nginx-stock-read-fallback/verify.sh](../../labs/nginx-stock-read-fallback/verify.sh)。2026-12-07 历史记录中 NGINX 1.30.8 回环主备返回 503、200 时读到 7，两边都 503 时保留错误且没有第三次访问。本轮没有复跑该项。

## 接入边界

- 只重发无副作用的库存读取，无写入需要补偿。展示结果不能保证下单成功。对预留、取消或扣减，另查[下单库存预留](checkout-stock-reservation.md)。若是下架后旧值又可见，查[库存事件与缓存版本](stock-display-out-of-order.md)。
- 应用重试和代理切换叠加会放大源站请求。先选一层负责重发，再核算总调用时间和实际访问次数。三条方案分别验证，尚未验证跨层组合、跨副本总并发上限或真实库存数据一致性。
- [维护记录](../maintenance-log.md)可按日期和“库存”查证版本及范围。组件入口见[服务治理](../components/service-tools.md)和[流量路由](../components/traffic-routing.md)。
