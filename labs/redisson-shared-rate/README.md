# Redisson + Valkey 跨实例共享报价接口额度

只有账号总额时用下面的单限流器。需要同时限制每店和总量时，见[同一固定窗口的两级判断](#account-and-shop)。[按报价场景比较方案](../../docs/scenarios/quote-request-quota.md)。

## 适用场景

两个报价服务实例都调用同一个供应商接口，而供应商给整个应用分配一份调用额度。用同名限流器共享额度，避免每个应用实例分别消耗一份预算。

| 组件 | 分工 |
| --- | --- |
| [Redisson](../../docs/components/search-cache.md#redisson) | 通过 `RRateLimiter` 初始化策略，并在发出报价请求前尝试取得许可。 |
| [Valkey](../../docs/components/search-cache.md#valkey) | 保存限流器的配置和已用额度，让不同 JVM 的 Redisson 客户端读写同一份状态。 |

## 接入步骤

1. 各实例使用同一个 Valkey 部署、逻辑库和限流器名称。示例连接本机 Valkey，使用 `quote-api:global`。
2. 启动时用 `trySetRate(RateType.OVERALL, 2, Duration.ofHours(1))` 初始化。这里用较长间隔观察本轮额度用尽。已有配置时 `trySetRate` 返回 `false`，已设的额度仍生效。
3. 调供应商接口前调用 `tryAcquire()`。取得许可才发出请求，返回 `false` 时由调用方处理限流结果，例如返回 429。

```java
RRateLimiter limiter = client.getRateLimiter("quote-api:global");
limiter.trySetRate(RateType.OVERALL, 2, Duration.ofHours(1));

if (limiter.tryAcquire()) {
    // Send the vendor quote request.
}
```

各应用通过相同限流器名称共享额度。Redisson 客户端由应用复用，退出时关闭。

## 本地验证

需要 JDK 17+ 和 Valkey 8.1.12 的 `valkey-server`。Apple Silicon 上构建二进制的命令见 [Valkey + Lettuce 实验](../valkey-client-cache/README.md#验证方法)。从仓库根目录运行以下命令并替换二进制路径。

```sh
VALKEY_SERVER=/absolute/path/to/valkey-server ./mvnw -B -f labs/redisson-shared-rate/pom.xml clean verify
```

测试启动临时 Valkey 实例，仅监听回环地址，使用两个独立 JVM 访问。结束时关闭进程并清理临时文件。

| 操作 | 结果 |
| --- | --- |
| JVM A 配置总额度为 2 并尝试获取 | 成功，剩余额度为 1 |
| JVM B 尝试用 99 覆盖已设额度，再尝试获取 | 初始化返回 `false`，获取第二个许可成功 |
| JVM A 再次尝试获取 | 返回 `false`，全局剩余额度为 0 |

原单限流器用例只验证同名初始化与跨 JVM 扣减。下文的窗口恢复和 HTTP 状态属于另一套双层方案，未验证节点切换。

## 实测记录

2026-11-24 在 macOS 26.5 ARM64、JDK 17.0.16、Redisson 4.8.0 和 Valkey 8.1.12 上运行上述命令，1 项集成测试通过。A、B 分别取得一个许可，A 继续申请被拒绝，剩余额度为 0。

## 官方资料

- [Redisson 4.8.0](https://github.com/redisson/redisson/releases/tag/redisson-4.8.0) · [RRateLimiter 示例与配置](https://redisson.pro/docs/data-and-services/objects/#ratelimiter)
- [Valkey 8.1.12](https://github.com/valkey-io/valkey/releases/tag/8.1.12)

<a id="account-and-shop"></a>
## 多实例同时限制供应商总量和每店用量

**解决什么业务问题？** 两个报价入口共用一个供应商账号。按整分钟算，账号最多查 3 次，每家店最多查 2 次。A 店查满后，拒绝 A 的下一次查询不应吃掉 B 的最后一次机会。供应商总额耗尽时，拒绝 C 也不应增加 C 的用量。

**建议怎么使用？** 在实际发出报价请求前，用 [QuoteQuota](src/main/java/io/github/middlewarelab/redisson/QuoteQuota.java) 调一次 [Valkey Lua 脚本](src/main/resources/quote-quota.lua)。两项都够才记一次。连续调用两个独立的 `tryAcquire()`，无论先取哪一份，第二份失败时第一份都已被消耗。若只限制共享总量，前面的单限流器更简单。

### 接入步骤

1. 使用 JDK 17+ 和 [Redisson 4.8.0](pom.xml)。把 Java 类和 Lua 资源随应用打包，所有入口复用同一 Valkey 库。复用客户端，按[测试连接](src/test/java/io/github/middlewarelab/redisson/ValkeyFixture.java)设置有限超时，禁用额度请求的自动重试。示例没有访问任何外部供应商。
2. 由配置发布方在**全新测试账号**上一次性初始化下表的策略。示例等价命令是 `HSET quote:policy:{vendor} rule 60:3:2 through 0`。三个数字依次为固定窗口秒数、账号上限、单店上限。策略不设过期。已有账号不得重置 `through`，更不能由旧应用启动时自动覆盖规则。
3. 后端按实际共享额度的供应商账号选键，用已确认的门店 ID 调用，不能直接相信请求头。示例每次尝试扣 1 次，门店上限相同。调用方式如下。

```java
// 初始化一次，client 为已连接的 RedissonClient
var quota = new QuoteQuota(client, "vendor", 60, 3, 2);
// 每次尝试发往供应商之前
var decision = quota.acquire(verifiedShopId);
```

只有 `ALLOW` 可以发出请求。`SHOP_LIMIT` 和 `ACCOUNT_LIMIT` 返回 429，用 `retryAfterSeconds()` 填写 `Retry-After`。两者都超限时先报门店。额度服务异常停止转发，示例返回 503。[回环 HTTP 接入和逐项断言](src/test/java/io/github/middlewarelab/redisson/QuoteQuotaTest.java)展示了三种路径。

| Valkey 键 | 内容与作用 |
| --- | --- |
| `quote:policy:{vendor}` | 不随计数过期，保留规则和已开启窗口的截止毫秒 `through`。旧副本即使抢在新窗口第一个到达也须匹配规则。 |
| `quote:fixed:{vendor}` | 临时哈希，保存本窗规则、`total` 和已使用的 `shop:A` 等字段。一次 `HSET` 更新两项计数，过期点固定，后续访问不续期。 |

脚本从 Valkey `TIME` 取时，以 Unix 纪元为起点对齐窗口。60 秒就是每个整分钟，等待秒数向上取整。若当期计数缺失但 `through` 仍在未来，拒绝重新发额，到下一个窗口才恢复。收到 503 时，先在同一库只读核查 `HMGET quote:policy:{vendor} rule through`、`HMGET quote:fixed:{vendor} policy total shop:A` 和 `PEXPIRETIME quote:fixed:{vendor}`。排查混版、失效时间和实例可用性。旧窗仍在时规则不符会暂停放行，正常换版应协调所有入口在边界切换。

### 运行与证据

沿用上方 Valkey 8.1.12 的构建方式，从仓库根执行本模块的 `clean verify`。测试使用本机随机回环端口、临时数据目录和合成门店。两个入口使用同一 JVM 内的两个独立 Redisson 客户端，另有原例单总量跨 JVM 测试。

```sh
VALKEY_SERVER=/absolute/path/to/valkey-server ./mvnw -B -ntp -f labs/redisson-shared-rate/pom.xml clean verify
```

2026-12-19 在 macOS 26.5 arm64、JDK 21.0.5、Maven 3.9.11、Redisson 4.8.0、Valkey 8.1.12 上实测。模块共 8 项通过，无跳过，重复运行结果一致。关键输出以 `QUOTA` 开头。

| 操作 | 实际核对 |
| --- | --- |
| 分开取两个许可，第二个已用完 | 两种顺序都丢了第一个许可 |
| 60 秒共 3 次、每店 2 次 | 供应商对 A 首次返回 503，重试 200，再试 429。B 为 200，C 为 429。供应商共收到 A 两次、B 一次。总数 3，C 没有计数。 |
| 两入口、四家店共 16 个并发请求，改用总量 5、每店 2 的独立环境 | 5 个 200、11 个 429。供应商恰收 5 次，每店最多 2 次，逐店与哈希一致。具体胜出者不固定。 |
| 同店访问两个账号、规则缺失、窗内换版或移除过期时间 | 两个账号各放行一次。异常状态返回 503，未增加供应商请求。 |
| 3 秒固定窗、账号和门店均限 1 次 | 等到新窗口后旧配置先到返回 503，正确配置恢复到 200。关闭 Valkey 后返回 503，供应商仍只收到两次。 |
| 仅丢失窗口计数，保留上次截止时间 | 当期 B 返回 503，下一窗 B 恢复 200 |

曾分别复现旧副本先到、窗口计数丢失导致预期 503 却放行 200。补上独立规则及截止时间核查后，两条回归均通过。

### 失败与适用边界

- 统计授权发出的尝试。拿到许可后如果进程退出，可能少用一次。供应商报错或超时时不自动返还。若业务允许重试，每次重新申请。配额请求本身超时也可能已经扣减，停止本次转发。
- 脚本执行期间其他命令无法穿插，脚本报错可能留下此前写入。新窗先记截止时间，计数未写成时保守拒绝。计数缺失与过期时间被破坏是不同故障，后者应先隔离并核账，不能盲删重建。
- 固定窗口两侧可以连续突发。服务端时钟偏差、网络在途或底层自动重传都可能让供应商实际接收次数与准入窗口不同。若按任意连续 60 秒计费或要求严格保障每店保底量，需要另选算法。
- 所有入口必须共用状态并使用专用键。未验证集群切换、时钟回拨、元数据和计数共同回档、部分字段丢失、热点账号负载或真实供应商接口。状态不可信时暂停流量，核对供应商账单与窗口后再恢复。

[业务选型](../../docs/scenarios/quote-request-quota.md) · [Redisson 脚本接口](https://redisson.pro/docs/server-side-scripting/) · [Redisson 4.8.0 示例](https://github.com/redisson/redisson/blob/redisson-4.8.0/redisson/src/test/java/org/redisson/RedissonScriptTest.java) · [Valkey 脚本执行](https://valkey.io/topics/eval-intro/) · [TIME](https://valkey.io/commands/time/) · [PEXPIRETIME](https://valkey.io/commands/pexpiretime/) · [PEXPIREAT](https://valkey.io/commands/pexpireat/) · [Retry-After](https://www.rfc-editor.org/rfc/rfc9110.html#section-10.2.3)
