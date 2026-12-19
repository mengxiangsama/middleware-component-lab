# 多个报价入口共用供应商额度，怎样防止一家店用完全部次数？

**解决什么业务问题？** 每个整分钟，同一供应商账号最多查 3 次，每店最多查 2 次。A 店换个应用实例仍只能用两次。A 超额被拒时，B 应能用掉剩余的一次。总额用完后，C 的尝试不能增加它的用量。

**建议怎么使用？** 如果两级上限都约束每次发往供应商的请求，在出站前用一次共享判断，全部满足才同时计数。仅按店保护本地服务时，用独立令牌桶即可。先问清楚额度属于哪个账号、按自然分钟还是任意连续 60 秒统计，以及失败尝试是否计费。

| 已有条件 | 选型与取舍 |
| --- | --- |
| 多个入口共用供应商账号，要求固定窗口内同时检查总量和单店上限 | [Redisson + Valkey 双层限流](../../labs/redisson-shared-rate/README.md#account-and-shop)。拒绝时两边都不扣，需要共享存储、准确时钟和统一策略。门店上限不能保证每家都有保底份额。 |
| 只需要各实例共用一个总量 | [同名 RRateLimiter](../../labs/redisson-shared-rate/src/test/java/io/github/middlewarelab/redisson/SharedRateTest.java) 使用 `OVERALL`，初始化后共享许可。无需自己维护两级计数，未证明按供应商整分钟重置。 |
| 单个 Java 进程按店限流，需要随时间补充令牌 | [Bucket4j](../../labs/bucket4j-http-quota/README.md) 可返回 429 和等待秒数。每个进程各有余额，扩容会增加合计可用量。 |
| 商户共用出口 IP，需要在代理层隔离流量 | [HAProxy 商户限流](../../labs/haproxy-merchant-rate/README.md) 按认证所得商户统计请求速率。单网关实验未验证多网关合计或供应商总量。 |

## 在哪里接入

1. 配置方预先发布账号的规则。当前示例使用 `v2:60:3:2`，已有账号先看[计数字段校验与换版](#counter-integrity)。报价服务复用 Redisson 客户端，按供应商账号初始化 [QuoteQuota](../../labs/redisson-shared-rate/src/main/java/io/github/middlewarelab/redisson/QuoteQuota.java)。从可信身份取门店，在缓存未命中、确需向外查询时申请一次。
2. [Lua 脚本](../../labs/redisson-shared-rate/src/main/resources/quote-quota.lua) 用 Valkey 时间算出固定窗口，核对当前规则和已开启窗口的截止时间，一次读取总量和单店用量。先取一个许可再取另一个会在第二步失败时白扣，无论顺序如何。
3. 获准才调用。超限返回 429 和向上取整的等待秒数，等到再试时仍需重新竞争。配置不符、共享存储不可用或本窗计数异常时停止转发，返回 503。供应商已收到请求但返回 503 时仍算一次。授权后进程退出可能少用一次，不盲目退还。
4. 本例只控制发出前的准入。若供应商按实际接收时刻、任意连续窗口或特定时区结算，要先核对时钟、网络延迟和窗口边界。不能据此保证供应商永不返回 429。

## 运行与核对

从仓库根执行。使用 JDK 17+，按[构建说明](../../labs/valkey-client-cache/README.md#验证方法)准备 Valkey 8.1.12 后替换二进制路径。只验证单进程令牌桶时运行第二条即可。

```sh
VALKEY_SERVER=/absolute/path/to/valkey-server ./mvnw -B -ntp -f labs/redisson-shared-rate/pom.xml clean verify
./mvnw -B -ntp -f labs/bucket4j-http-quota/pom.xml clean verify
```

- **2026-12-19，macOS 26.5 arm64、JDK 21.0.5、Maven 3.9.11**。[原共享模块的 8 项测试与证据](../../labs/redisson-shared-rate/README.md#account-and-shop)使用 Redisson 4.8.0、Valkey 8.1.12。原单总量实验跨两个 JVM 各领一次。新[双层限流测试](../../labs/redisson-shared-rate/src/test/java/io/github/middlewarelab/redisson/QuoteQuotaTest.java)用同一 JVM 内两个回环 HTTP 入口、独立客户端与合成供应商。总量 5、单店 2 时并发 16 次，5 次转发，11 次 429，逐店比对源站和计数。另验计数丢失后等到下窗、规则混版及停服。加入字段校验后同日复测 13 项，见[新增证据](../../labs/redisson-shared-rate/README.md#counter-integrity)。
- **2026-12-19 06:30 轮次，同机复跑**。[Bucket4j 8.23.0 的 3 项测试](../../labs/bucket4j-http-quota/src/test/java/io/github/middlewarelab/quota/ShopQuotaServerTest.java)使用真实 HTTP 和可控时钟。并发 8 次放行 3 次，另 5 次为 429。等待 2 秒对应的令牌恢复按推进时钟验证。
- **2026-12-03 历史记录**。[HAProxy 3.5.0](../../labs/haproxy-merchant-rate/README.md) 在 macOS arm64 上验证同 IP 商户 A 第四次被拒，B 仍成功。本轮未复跑。以上均未接真实供应商或验证跨机切换。

若限制的是买家每天能购买的件数，转到[下单限购](checkout-stock-reservation.md)。每批拣货件数上限及整版配置发布见[仓区配额](warehouse-quota-reload.md)。一家物流商响应慢拖住整页时看[结算询价隔离和截止时间](carrier-quote-deadline.md)。

<a id="counter-integrity"></a>
## 门店用满后切到第二个入口，又能多查一次

**解决什么业务问题？** 一分钟每店限 2 次、账号限 3 次。A 已查满，计数键仍在，只有 A 的字段丢了。切换入口本身不能证明原因，先核对两个入口是否共用账号、规则和计数键。若直接把缺字段当成新门店，第三次也会到达供应商。另一个故障是账号总数从 3 退回 2，第四次查询被放行。

**建议怎么使用？** 继续在出站前用共享固定窗口。需要防止单字段丢失或单独改小时，所有入口使用[新版脚本](../../labs/redisson-shared-rate/src/main/resources/quote-quota.lua)，并协调规则切换。每个活跃门店多存一份计数，另存总数和活跃门店数以便核对。检查的字段数量固定。只限制账号总量时，仍可选上面的单限流器。

| 观察 | 决策和恢复 |
| --- | --- |
| 计数完整且用满 | 返回 429，按原截止时间给出等待秒数。重试仍需重新竞争。 |
| 总量、字段数或校验头不一致 | 整个账号停止转发，入口返回 503。不要用残缺的哈希回填。仅当规则和原截止时间可信、旧键正常到期时，下窗才能重新计数。 |
| 只有 A 的次数变小，字段数没变 | A 再申请时发现两份计数不同，返回 503。B 的字段完整且账号尚有容量时仍可用。若怀疑全库回档，应主动停用该账号并核账。 |
| 供应商收到请求后返回 503 | 该次已经占用额度。查供应商请求日志和入口拒绝原因，不要仅凭 HTTP 状态码返还次数。 |

已有账号从旧规则切换到 `v2:60:3:2` 时只更新 `rule`，保留 `through` 和计数键。新脚本会拒绝旧规则，切换后旧脚本也不能领额度。先协调所有入口和发布方，避免整窗不可用。[运行、换版和现场核对](../../labs/redisson-shared-rate/README.md#counter-integrity) · [HTTP 联调断言](../../labs/redisson-shared-rate/src/test/java/io/github/middlewarelab/redisson/QuoteQuotaTest.java)。

2026-12-19 在 macOS arm64、Redisson 4.8.0 和单节点 Valkey 8.1.12 实测。删字段后供应商只收到 A 的两次请求。单独调低总量后供应商仍只收到三次。双入口使用同 JVM 的独立客户端，供应商是本机回环 HTTP 服务。未覆盖计数与校验值一起回退、集群切换或真实供应商账单。
