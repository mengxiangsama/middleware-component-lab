# Redisson + Valkey 跨实例共享报价接口额度

只有账号总额时用下面的单限流器。需要同时限制每店和总量时，按[整分钟](#account-and-shop)或[任意连续 60 秒](#rolling-quota)选择。固定窗内要求签约门店晚到仍有次数时，选[指定门店保底](#reserved-shop)。按连续窗口给多个店保留次数，见[滑动窗多店保底](#rolling-reserved)。[按报价场景比较方案](../../docs/scenarios/quote-request-quota.md)。若[额度扣两次但供应商收到三次](#outbound-attempt)，还要核对 HTTP 自动重试。经代理后[主备各收一笔](#proxy-attempt)时，再检查同一请求的上游尝试次数。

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
2. 由配置发布方在**全新测试账号**上一次性初始化下表的策略。示例等价命令是 `HSET quote:policy:{vendor} rule v2:60:3:2 through 0`。已有旧规则先按[换版步骤](#counter-integrity)操作。`v2` 表示校验格式，三个数字依次为固定窗口秒数、账号上限、单店上限。策略不设过期。已有账号不得重置 `through`，更不能由旧应用启动时自动覆盖规则。
3. 后端按实际共享额度的供应商账号选键，用已确认的门店 ID 调用，不能直接相信请求头。示例每次尝试扣 1 次，门店上限相同。调用方式如下。

```java
// 初始化一次，client 为已连接的 RedissonClient
var quota = new QuoteQuota(client, "vendor", 60, 3, 2);
// 每次尝试发往供应商之前
var decision = quota.acquire(verifiedShopId);
```

只有 `ALLOW` 可以发出请求。`SHOP_LIMIT` 和 `ACCOUNT_LIMIT` 返回 429，用 `retryAfterSeconds()` 填写 `Retry-After`。两者都超限时先报门店。额度服务异常停止转发，示例返回 503。[回环 HTTP 接入和逐项断言](src/test/java/io/github/middlewarelab/redisson/QuoteQuotaTest.java)展示了三种路径。使用[带出站控制的入口](#outbound-attempt)时，由它内部完成申请，跳过上面独立的 `acquire` 调用。

| Valkey 键 | 内容与作用 |
| --- | --- |
| `quote:policy:{vendor}` | 不随计数过期，保留规则和已开启窗口的截止毫秒 `through`。旧副本即使抢在新窗口第一个到达也须匹配规则。 |
| `quote:fixed:{vendor}` | 临时哈希，保存本窗规则、`total`、`check` 和各店的 `shop:A`、`copy:A` 等字段。一次 `HSET` 写入，过期点固定，后续访问不续期。 |

脚本从 Valkey `TIME` 取时，以 Unix 纪元为起点对齐窗口。60 秒就是每个整分钟，等待秒数向上取整。若当期计数缺失但 `through` 仍在未来，拒绝重新发额，到下一个窗口才恢复。收到 503 时，先在同一库只读核查 `HMGET quote:policy:{vendor} rule through`、`HMGET quote:fixed:{vendor} policy total check shop:A copy:A` 和 `PEXPIRETIME quote:fixed:{vendor}`。排查混版、失效时间和实例可用性。旧窗仍在时规则不符会暂停放行，正常换版应协调所有入口在边界切换。

### 运行与证据

沿用上方 Valkey 8.1.12 的构建方式，从仓库根执行本模块的 `clean verify`。测试使用本机随机回环端口、临时数据目录和合成门店。两个入口使用同一 JVM 内的两个独立 Redisson 客户端，另有原例单总量跨 JVM 测试。

```sh
VALKEY_SERVER=/absolute/path/to/valkey-server ./mvnw -B -ntp -f labs/redisson-shared-rate/pom.xml clean verify
```

2026-12-19 在 macOS 26.5 arm64、JDK 21.0.5、Maven 3.9.11、Redisson 4.8.0、Valkey 8.1.12 上实测。初版模块共 8 项通过，无跳过。加入[字段校验和换版](#counter-integrity)后，同日三轮各 13 项通过，无跳过。关键输出以 `QUOTA` 开头。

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
- 固定窗口两侧可以连续突发。服务端时钟偏差、网络在途或底层自动重传都可能让供应商实际接收次数与准入窗口不同。本方按任意连续 60 秒准入可改用[滑动窗口](#rolling-quota)，需要保底时按时间口径选[固定窗单店保底](#reserved-shop)或[滑动窗多店保底](#rolling-reserved)。
- 所有入口必须共用状态并使用专用键。未验证集群切换、时钟回拨、元数据和计数共同回档、热点账号负载或真实供应商接口。状态不可信时暂停流量，核对供应商账单与窗口后再恢复。

[业务选型](../../docs/scenarios/quote-request-quota.md) · [Redisson 脚本接口](https://redisson.pro/docs/server-side-scripting/) · [Redisson 4.8.0 示例](https://github.com/redisson/redisson/blob/redisson-4.8.0/redisson/src/test/java/org/redisson/RedissonScriptTest.java) · [Valkey 脚本执行](https://valkey.io/topics/eval-intro/) · [TIME](https://valkey.io/commands/time/) · [PEXPIRETIME](https://valkey.io/commands/pexpiretime/) · [PEXPIREAT](https://valkey.io/commands/pexpireat/) · [Retry-After](https://www.rfc-editor.org/rfc/rfc9110.html#section-10.2.3)

<a id="counter-integrity"></a>
## 门店字段丢失、总数变小或换版时，如何避免多放一次？

**解决什么业务问题？** 显示总量仍有剩余，实际一家门店已经用满。旧脚本能发现整个键丢失，却把缺失的门店字段当作首次申请。如果只调低账号总量，下一店也可能获得并不存在的许可。

**建议怎么使用？** 对共享账号的固定窗口，在[出站前](src/main/java/io/github/middlewarelab/redisson/QuoteQuota.java)调用[同一段 Lua](src/main/resources/quote-quota.lua)核对当前账目再扣减。单次只读固定数量的字段，不在每次询价时扫描全部门店。代价是每个本窗用过额度的门店多一个字段。参见[场景与替代方案](../../docs/scenarios/quote-request-quota.md#counter-integrity)。

### 读懂两个层次的检查

- 账号级。临时哈希有 `policy`、`total`、`check` 三个固定字段。每家活跃门店有 `shop:<ID>` 和 `copy:<ID>` 两个字段。若 A 查两次、B 查一次，应看到 `total=3`、`check=3:2`、`HLEN=7`。脚本用字段数推算门店数，再和 `check` 中记录的总量、门店数核对。少一个字段、少一对或只降低总量时，即便新店来查也会被挡住。
- 门店级。请求 A 时读取 A 的两份计数。都缺失且账号检查通过才按新店处理，存在时必须相等、为正整数且符合额度和已用总数。只把 A 的数字从 2 改到 1，不改变字段数，A 被拒，B 仍可能正常使用剩余额度。不会主动检查所有其他店的数值。
- 放行时用一次 `HSET` 更新账号信息与申请门店的两份计数。完整但用满返回 429。检测到不一致时脚本在写入前报错，[网关](src/test/java/io/github/middlewarelab/redisson/QuoteQuotaTest.java)返回 503，不接触供应商、不延长窗口。不要把这种错误降级为单机限流后继续发送。

在有权限的隔离实例中可用以下只读命令核对示例账号。多条命令之间可能有新请求或换窗，只用于排查。实际准入在脚本内完成。

```text
HMGET quote:policy:{vendor} rule through
HMGET quote:fixed:{vendor} policy total check shop:A copy:A shop:B copy:B
HLEN quote:fixed:{vendor}
PEXPIRETIME quote:fixed:{vendor}
```

### 升级已有账号

1. 先确认所有入口都能停发或切到新版，规则发布方不会回写旧值。确认旧键截止时间与 `through` 一致。没有可信规则、过期时间丢失或怀疑整份状态回退时先停发核账，不能靠删键恢复。
2. 保持窗口长度和上限不变。仅在核实为同一账号、旧策略是 `60:3:2` 时，由唯一配置发布方把已有 `rule` 改为 `v2:60:3:2`，保留 `through`。不要对已有账号重跑新建命令。尽量在窗口边界协调切换，先停旧入口，等旧窗到期后启用新入口。
3. 如果提前改了规则，旧客户端因规则不同停止发放，新客户端因仍有旧窗结构也会停止。旧窗正常到期后新客户端可重新申请。回退也要停发、核账、保留截止时间并等到安全边界。升级和回退都不能通过把 `through` 归零来释放额度。

### 复现与实测范围

用上面的构建方法准备 Valkey 8.1.12，仓库根执行以下命令。只需服务端二进制，不需要已有服务。测试用随机回环端口、临时数据目录、独立 Redisson 客户端和记录实际请求次数的 HTTP 服务。

```sh
VALKEY_SERVER=/absolute/path/to/valkey-server ./mvnw -B -ntp -f labs/redisson-shared-rate/pom.xml clean verify
```

2026-12-19，macOS 26.5 arm64、JDK 21.0.5、Maven 3.9.11、Redisson 4.8.0、Valkey 8.1.12。[回归测试](src/test/java/io/github/middlewarelab/redisson/QuoteQuotaTest.java)包括以下场景。当时的日志可见 `QUOTA` 和 `Tests run: 13, Failures: 0, Errors: 0, Skipped: 0`。13 项包含原来跨 JVM 的单限流器测试。

| 操作 | 核对结果 |
| --- | --- |
| 用[旧脚本](https://github.com/mengxiangsama/middleware-component-lab/blob/af908b2eb33c2d63f33b875d0dd9736d1fb206af/labs/redisson-shared-rate/src/main/resources/quote-quota.lua)单独做对照 | 删掉 A 或只将 A 从 2 调到 1，A 第三次仍得到 200。只把账号总数从 3 改到 2，供应商收到第 4 次请求。 |
| 新版 4 秒窗，A 两次用满后删除 `shop:A` | A 和 B 都返回 503，供应商仍只收到 A 的两次请求。计数、策略及绝对到期点没有被拒绝请求改变。换窗 B 成功，只有 B 一份用量。 |
| A、B 各查一次，完整移除 A 两个字段 | `total=2` 仍在单店可用范围，字段数为 5 却应有两家店。新店 C 和 A 均返回 503，供应商只收两次。 |
| A 两次、B 一次，降低总数或移除校验头 | C 返回 503，供应商共收三次。只降低 A 字段的另一组测试中，A 被拦、B 成功，供应商收到 A 两次和 B 一次。 |
| 升级期间旧规则或旧窗仍在 | 新脚本拒绝，旧窗到期后 B 得到 200。另将旧脚本与新版在同一 Valkey 进程交替运行，旧脚本在新窗抢先也无法取得许可。 |
| 16 个请求同时走两个入口，账号上限 5，每店上限 2 | 转发 5 次，11 次返回 429，实际到达量、总数、门店数及各店两份计数吻合。 |

旧脚本对照和交替运行是在同机另做的检查，当时 13 项测试通过旧数据格式复现切换。两份值都在同一哈希里，同时回退且仍然互相吻合时可能查不出异常。未验证多机故障转移、同源回档检测、热账号吞吐或实际供应商账单。

官方资料见 [Valkey HMGET](https://valkey.io/commands/hmget/)、[HLEN](https://valkey.io/commands/hlen/)、[HSET](https://valkey.io/commands/hset/)、[HDEL](https://valkey.io/commands/hdel/)及 [8.1.12 哈希命令测试](https://github.com/valkey-io/valkey/blob/8.1.12/tests/unit/type/hash.tcl)。

<a id="rolling-quota"></a>
## 只有 1 秒之隔，为什么跨了整分钟又能查一轮？

**解决什么业务问题？** 供应商要求同一账号任意连续 60 秒最多查 3 次，每家店最多 2 次。A 在 12:00:59 连续查两次，12:01:00 仍不能再查。按整分钟清零会过早放行，按比例补令牌也可能提前返还额度。

**建议怎么使用？** 约束出站准入、各店上限一致且每个账号额度较小时，用一次共享判断保留逐次授权时间。若合同明确按自然分钟刷新，选[固定窗口](#account-and-shop)即可。只需要共享总量且接受限流器自身的时间语义时，优先用[单限流器](#适用场景)。[选型对照](../../docs/scenarios/quote-request-quota.md#rolling-quota)另列单进程和网关选项。

### 配置与接入

1. 沿用本模块 [Redisson 4.8.0](pom.xml) 和 [Valkey 回环测试配置](src/test/java/io/github/middlewarelab/redisson/ValkeyFixture.java)。在同一库按真实供应商账号使用 `quote:policy:{vendor}`。仅由发布端对**已确认没有在途请求、没有遗留用量的全新测试账号**初始化。见[测试中的 provisionRolling](src/test/java/io/github/middlewarelab/redisson/QuoteQuotaTest.java)，脚本同时检查策略键和固定窗键不存在，才一次写入以下四个字段。出现空库或读失败时禁止服务自动补建。
2. `rule` 和 `through` 都写入 `rolling1:60:3:2`，后三段是窗口秒数、总上限、单店上限。非数字的 `through` 防止固定窗程序把它当成正常的到期点。初始 `grants` 和 `mirror` 都是字符串 `0|`，策略键无 TTL。两份历史用于发现单字段损坏，不能证明整个库没有同步回退。
3. 每个入口复用客户端，为该账号构造 [QuoteQuota](src/main/java/io/github/middlewarelab/redisson/QuoteQuota.java)。门店取自已验证的身份。仅在确定需要访问供应商时申请一次，关闭透明重试。每次新的出站尝试都要重新申请。

```java
var quota = QuoteQuota.rolling(client, "vendor", 60, 3, 2);
var decision = quota.acquire(verifiedShopId);
```

[Lua](src/main/resources/quote-rolling.lua)通过 Valkey 获取服务端时间  `TIME`，以微秒为单位保留 `(当前时间 − 窗口长度, 当前时间]` 的许可。每个条目保存时间和门店，相同微秒的两次授权也分别计数。两级均有余量时追加一次授权，连同仍有效的条目用一次 `HSET` 更新两份历史。拒绝时不改任何字段，即使有过期记录也只在内存中排除。成功写入时才清除过期记录，空闲账号最多留下最后一窗的数据。

该实现每次判断都遍历单个账号的有界历史。在读取内容前先检查字段长度，窗口范围为 1 至 3600 秒，总量 1 至 256 次，单店上限不能超过总量。这是本示例的限制。脚本执行期间会阻塞同节点的其他命令，高吞吐账号需另行压测和设计。

### 拒绝、失败与切换

| 观察 | 调用方处理 |
| --- | --- |
| `ALLOW` | 最多发起一次。供应商收到后返回 503，或调用方获准后没发出，都保留用量。许可本身不按业务请求号去重。 |
| `SHOP_LIMIT` 或 `ACCOUNT_LIMIT` | 不转发，返回 429。取两级限制各自最早可用时间中较晚者，向上取整填入 `Retry-After`。无预留，重试还要申请。 |
| 脚本异常、连接中断、许可响应未知 | 停止转发，示例返回 503。不要在额度未知时换客户端绕开判断、清空历史或直接退还次数。 |
| 规则不符、历史不全、有未来记录、策略带过期时间 | 停止该账号的转发。用 `PTTL quote:policy:{vendor}` 核对无过期时返回 -1，受限环境内核对 `HMGET quote:policy:{vendor} rule through grants mirror`。向独立用量记录核实，不能据损坏字段推断可用量。 |

固定窗与滑动窗复用策略键，滑动窗会拒绝仍存在 `quote:fixed:{vendor}` 的账号。切换前停用所有入口，排空在途和重试，按最后可能发生的用量等待新旧窗口中较长者，核对真实结算后再由发布端协调更新全套规则和状态。只改 `rule` 会被拒绝。此处是保守的切换建议，未验证在线迁移。

### 运行与核对

在仓库根使用 [Valkey 8.1.12 本地构建说明](../valkey-client-cache/README.md#验证方法)准备可执行文件。把下面的路径替换为实际路径。第一条跑完整模块，跨边界测试默认用 5 秒。第二条单跑真实 60 秒边界，可能需要等待两个以上的自然分钟。

```sh
VALKEY_SERVER=/absolute/path/to/valkey-server ./mvnw -B -ntp -f labs/redisson-shared-rate/pom.xml clean verify
VALKEY_SERVER=/absolute/path/to/valkey-server ./mvnw -B -ntp -f labs/redisson-shared-rate/pom.xml \
  -Dquote.rolling.realMinute=true '-Dtest=QuoteQuotaTest#rollingGrantsAgeOneAtATimeAcrossFixedBoundary' clean verify
```

**2026-12-19 实测**　macOS 26.5 arm64、JDK 21.0.5、Maven 3.9.11、Redisson 4.8.0、Valkey 8.1.12。依赖已缓存，本轮 Maven 加 `-o`。两个回环 HTTP 入口各用独立客户端，另设合成供应商。每个测试启动单独的本机 Valkey。对照组使用独立固定窗账号，只核对其许可。

| 核对点 | 观察 |
| --- | --- |
| 先 B 后 A、A，跨整窗 | 真实 60 秒跨整分钟时，固定窗对照账号已获准，滑动窗 A 和 C 仍分别等待 44 秒和 19 秒。B 的首次请求到达供应商后返回 503，也占一次。B 到期后 C 先获准，A 仍受限。A 的两次到期后可再查。 |
| 60 秒内总量 5、单店 2 | 4 家店经两个入口并发 16 次，5 次转发，11 次 429。按店核对历史和供应商收到的次数，每店不超过 2。 |
| A 获准后故意不转发 | A 重试仍被拒，只有 B 到达供应商。删除策略后 C 得到 503。 |
| 错误配置与存储故障 | 历史缺失、镜像不一致、乱序、未来时间、异常长度、混用规则、残留固定窗、设置 TTL 或停服时均停止转发。 |
| 同时授权与容量上界 | 注入同一微秒两条 A 记录，B 用最后一次，C 被拒。另预置 255 条，接受第 256 条后再拒绝。这里是构造历史后真实执行脚本。 |

日志核对 `ROLLING boundary`、`ROLLING race` 以及完整模块 `Tests run: 19, Failures: 0, Errors: 0, Skipped: 0`。仅单限流器旧用例跨两个 JVM。普通滑动窗按本方许可时间计算，不保证供应商实际收包间隔或门店保底份额。未验证真实计费、系统时钟前跳、全库回档、集群切换和高并发容量。

参考 [Valkey TIME](https://valkey.io/commands/time/)、[脚本执行与阻塞](https://valkey.io/topics/programmability/)、[HSET](https://valkey.io/commands/hset/) 和 [Redisson 脚本示例](https://github.com/redisson/redisson/blob/redisson-4.8.0/redisson/src/test/java/org/redisson/RedissonScriptTest.java)。

<a id="rolling-reserved"></a>
## 任意连续 60 秒内，两个签约店都要留出查价次数

**解决什么业务问题？** 假设一个供应商账号最多允许 5 次出站尝试，每店最多 3 次。A 店要保留 2 次，B 店要保留 1 次。普通店 C、D 如果先用掉 5 次，即使没有一家超出单店上限，两个合同也都无法兑现。验收时让普通店先并发询价，再让 A 和 B 从两个入口发请求，核对真实转发次数和每笔到期后谁能再查。

**建议怎么使用？** 当计时点是本方取得出站许可、单账号预算较小且可以接受空置时，用一个账号、一份带保底表的滑动窗口历史。若没有保底要求，用[普通滑动窗](#rolling-quota)可以充分使用余额。若按自然分钟计费且只保一家，用[固定窗单店保底](#reserved-shop)。先核实供应商如何计时、失败是否计费和保底对象。这里保留的是申请机会，不能保证报价成功。

### 接入步骤

1. 复用 [Maven 依赖](pom.xml)和[本机 Valkey 配置](src/test/java/io/github/middlewarelab/redisson/ValkeyFixture.java)。同一供应商账号的所有入口共用一个 Valkey 库。由配置发布端确认这是无历史和在途请求的**新账号**，再按 [provisionRule](src/test/java/io/github/middlewarelab/redisson/QuoteQuotaTest.java) 检查固定窗键和策略键均不存在，一次写入无 TTL 的哈希 `quote:policy:{vendor}`。字段 `rule`、`through` 均为 `rolling2:60:5:3:A:2:B:1`，`grants`、`mirror` 均为 `0|`。空库不能作为新账号的证明。
2. 规则依次为版本、窗口秒数、总上限、单店上限、按 ASCII 店号排序的店号与保底次数对。店号区分大小写，沿用 1 至 64 位字母、数字、下划线或短横线。窗口 1 至 3600 秒，每店上限不超过总量，总量最多 256。每项保底为正整数，不超过单店上限，合计必须小于总量，至少留下一个共享名额。配置解析阶段先拒绝重复店号，已覆盖同名键的 Map 无法还原原始冲突。
3. 每个出站入口复用 [QuoteQuota](src/main/java/io/github/middlewarelab/redisson/QuoteQuota.java) 与 [SupplierQuotes](src/main/java/io/github/middlewarelab/redisson/SupplierQuotes.java)。下面的 `client` 是 Redisson 客户端，`baseUri` 是配置好的供应商根地址，路径以斜杠结尾。示例将门店作为路径段。服务关闭时关闭 `outbound`，按应用生命周期释放客户端。

```java
var quota = QuoteQuota.rollingReserved(client, "vendor", 60, 5, 3,
        java.util.Map.of("A", 2, "B", 1));
var outbound = new SupplierQuotes(quota, baseUri);
var reply = outbound.quote(verifiedShopId);
```

门店从已验证的业务上下文取得。`quote` 内部只领一次，外层不要再调 `acquire`。供应商收到后返回 503 仍计一次，丢回包也不自动退额。仅当业务允许重试且剩余时间足够时重新领额。另需排查[代理透明切备](#proxy-attempt)。

### 为什么最早过期的那笔不一定能让另一家店重试？

[脚本](src/main/resources/quote-rolling.lua)在 Valkey 中读取 `TIME` 和同一份历史。对区间 `(当前时间 − 窗口长度, 当前时间]` 内的尝试，计算**已经用掉的次数，加上各签约店仍未使用的保底**。先检查单店上限。未达上限时，如果本店还有未用的保底或公共余额足够，就放行。写入时一次更新两份历史。保底按当前用量计算，不给某一条记录永久贴上“专用”标记。

| 最近的有效尝试，按先后排列 | 申请结果 |
| --- | --- |
| C、D | 普通店再来会收到 `RESERVED_FOR_SHOP`。剩下 3 次分属 A、B。 |
| A、A、B、C、C | 此时账号已满。第一笔 A 到期，恢复的是 A 自己的机会。D 仍要等第一笔 C 到期。 |
| A、A、A、C、B | A 多用了一次公共份额。最早那笔 A 到期后即可释放一次公共额度。 |
| C、A、A、A、B | 即使 C 先到期，A 仍触及单店上限。A 要等自己的第一笔到期。 |

拒绝时返回 429，策略哈希保持原样。脚本只在内存中按时间顺序移除记录，每次重新判断申请店，取最早可用时刻，向上取整得到 `Retry-After` 秒数。假设此间无人新领，重试仍要重新竞争。没有排队承诺，也不会把未用份额临时借出去。

**失败和换版。** 缺策略、分配表错版、历史单侧损坏、保底加用量已超预算、服务不可用或许可结果未知时停止转发。入口的 `quota unavailable` 与供应商的 503 要分开查。核对原策略和用量，勿直接补空历史。旧版 `rolling1`、固定窗与新版配置不能共用不同的计数键并行放行。切换前需协调全部入口停发、处理在途请求、核对旧用量并等待新旧窗口都不再覆盖旧尝试，再按受控流程发布一致规则。这里仅测混版拒绝，未验在线迁移。

### 实测与查账

普通用户准备 JDK 17+ 和 [Valkey 8.1.12 本机二进制](../valkey-client-cache/README.md#验证方法)，从仓库根运行。将路径指向自己的 `valkey-server`，无需安装常驻服务。第一条用 8 秒窗口快速验逐笔到期。第二条对同一用例使用真实 60 秒，约需 90 秒。第三条运行模块常规回归。

```sh
export VALKEY_SERVER=/absolute/path/to/valkey-server
./mvnw -B -ntp -f labs/redisson-shared-rate/pom.xml '-Dtest=QuoteQuotaTest#protected*,RollingReservationTest' clean verify
./mvnw -B -ntp -f labs/redisson-shared-rate/pom.xml -Dquote.rolling.realMinute=true '-Dtest=QuoteQuotaTest#protected*' clean verify
./mvnw -B -ntp -f labs/redisson-shared-rate/pom.xml clean verify
```

2026-12-23，macOS 26.5 arm64、JDK 21.0.5、Maven 3.9.11（本次用已缓存的同版 Maven 离线运行）、Redisson 4.8.0、Valkey 8.1.12、Apache HttpClient 5.6.5。[双入口 HTTP 测试](src/test/java/io/github/middlewarelab/redisson/QuoteQuotaTest.java)通过两个独立 Redisson 客户端访问同一临时实例。对照策略记录、响应头和合成供应商实际收到的请求。等待秒数随调度变化，断言用调用前后两次服务端取时限定范围。

```text
PROTECTED expiry 60s: A wait=30 D wait=60; first A aged -> D=429 A=200; both C aged -> D=200 B=200; active=A,D,B
PROTECTED seeded: C aged cannot bypass A cap; oldest of A3 releases shared; supplier=0
PROTECTED mixed rules, impossible C3 history, marker mismatch and outage=503; A=3 B=1 C=1
PROTECTED race: ordinary 2/8, A=503,200 B=200,429; supplier=5 grants=5
PROTECTED exhaustive: histories=459 decisions=1836
```

并发组普通店 8 次先放行 2 次，A 的第一次 503 和第二次 200 都计入，B 成功一次，额外一次被拒。真实 60 秒组起初按 A、A、B、C、C 排列。第一笔 A 过期后 D 仍被拒，A 可以补上。两笔 C 都过期后 D 和 B 依次成功。全程供应商收到 A 三次、B 两次、C 两次、D 一次，最终窗口内只剩 A、D、B。

[枚举对照](src/test/java/io/github/middlewarelab/redisson/RollingReservationTest.java)另用合成时间记录直接初始化测试库，分别对四家店的 459 种可行顺序核对下一次申请，共 1836 次。它检查准入、拒绝原因、等待时间及拒绝时历史不变，未向供应商发送这 1836 个请求。常规回归 33 项全部通过。未验真实收包计费、按账单退款、保证成功、提前出借、双份历史同时回退、跨机切换或大账号吞吐。

参考 [Valkey EVAL](https://valkey.io/commands/eval/)、[TIME](https://valkey.io/commands/time/)、[HSET](https://valkey.io/commands/hset/)、[8.1.12 脚本测试](https://raw.githubusercontent.com/valkey-io/valkey/8.1.12/tests/unit/scripting.tcl)、[Redisson 脚本说明](https://redisson.pro/docs/server-side-scripting/)和 [4.8.0 测试](https://raw.githubusercontent.com/redisson/redisson/redisson-4.8.0/redisson/src/test/java/org/redisson/RedissonScriptTest.java)。

<a id="reserved-shop"></a>
## 普通门店先来查价时，为指定门店保留两次机会

**解决什么业务问题？** 账号按自然分钟允许 5 次尝试，每店至多 3 次。普通门店先查，签约店 A 仍要能从任一入口取得两次许可。A 先来可争取第 3 次，所有店加起来不能超过 5 次。

**建议怎么使用？** 适用于一个账号只给一家店保底、且能接受闲置的情况。只限制某家店最多用几次时选[普通双层计数](#account-and-shop)。若要求任意连续 60 秒限流，根据合同选[普通滑动窗口](#rolling-quota)或[滑动窗多店保底](#rolling-reserved)。比较[按店令牌桶、账号总限额和代理限流](../../docs/scenarios/quote-request-quota.md)。

### 接入与恢复

1. 准备 JDK 17+、[Redisson 4.8.0](pom.xml) 和所有入口共用的 Valkey 库。沿用[客户端超时和重试设置](src/test/java/io/github/middlewarelab/redisson/ValkeyFixture.java)。仅由配置发布方为**确认从未使用的隔离账号**执行 `HSET quote:policy:{vendor} rule v3:60:5:3:A:2 through 0`。规则依次给出版本、窗口秒数、账号上限、单店上限、保底店 ID 和保底次数。保底至少 1，不能超过任一上限。策略键不设过期。
2. 将 [QuoteQuota.java](src/main/java/io/github/middlewarelab/redisson/QuoteQuota.java) 和 [quote-quota.lua](src/main/resources/quote-quota.lua) 一起打包。在报价服务复用客户端和下方策略对象。缓存未命中、确实要向外发出请求时，从认证结果取门店 ID，不能由请求方选择保底身份。

```java
var quota = QuoteQuota.reserved(client, "vendor", 60, 5, 3, "A", 2);
var decision = quota.acquire(verifiedShopId);
```

3. 仅 `ALLOW` 才转发一次。脚本以 Valkey 时间对齐窗口，核对当前店和 A 的计数及副本，并计算 `尚需保留 = max(2 - A 已用, 0)`。普通店申请时，若剩余全部属于 A，返回 `RESERVED_FOR_SHOP`。它和 `SHOP_LIMIT`、`ACCOUNT_LIMIT` 都返回 429，等待 `retryAfterSeconds()` 秒后重新竞争。拒绝不写入，不延长截止时间。A 的到来只会消耗已保留的机会或公共余量，不会重复预扣。
4. 许可按尝试计，供应商返回 503、客户端超时或领完许可后退出都不自动返还。再次尝试需再领一次。若脚本失败、规则不一致或 A 的正副本冲突，在入口返回 503，停止转发。用 `HMGET quote:policy:{vendor} rule through` 和 `HMGET quote:fixed:{vendor} policy total check shop:A copy:A` 对照 `PEXPIRETIME quote:fixed:{vendor}`。若规则与原到期时间可信且只有本窗计数损坏，等待原键过期后再试。若怀疑整库回档，停发并用独立用量记录核账。
5. 已有普通固定窗账号升级时先协调入口停发，核对策略与原截止时间，保留同一对键和 `through`。保持窗口和两级上限不变，仅由发布方更改 `rule`。旧计数仍在时新版拒绝放行，等旧窗自然结束后再开新入口。保底店或次数配置不一致也会拒绝。若调用方使用穷举分支，升级时补齐新的拒绝原因。不要删键、双写两套计数或从滑动窗直接改规则。

### 复现与核对

按[本机构建步骤](../valkey-client-cache/README.md#验证方法)准备 Valkey 8.1.12，在仓库根替换二进制路径。第一条仅跑保底，第二条跑完整模块，使用本机回环地址、临时数据目录和独立进程。两个 HTTP 入口在同一 JVM 中各用一个客户端，另有合成供应商按门店记录实收次数。测试用固定路由代表已认证身份。

```sh
export VALKEY_SERVER=/absolute/path/to/valkey-server
./mvnw -B -ntp -f labs/redisson-shared-rate/pom.xml '-Dtest=QuoteQuotaTest#reserved*' clean verify
./mvnw -B -ntp -f labs/redisson-shared-rate/pom.xml clean verify
```

**2026-12-20 实测**　macOS 26.5 arm64、JDK 17.0.16、Maven 3.9.11、Redisson 4.8.0、单节点 Valkey 8.1.12。依赖已缓存，两条均加 `-o`。核对 [QuoteQuotaTest](src/test/java/io/github/middlewarelab/redisson/QuoteQuotaTest.java) 的断言和以下 `RESERVED` 日志。普通店之间的获准顺序不固定。

| 日志与条件 | 观察到的业务结果 |
| --- | --- |
| `race`，60 秒，B/C/D 从两个入口并发 12 次 | 3 次转发、9 次 429。再查被保留的余量时计数和过期点不变。晚到 A 连续获准 2 次，再查账号用尽。供应商共收 5 次。 |
| `supplier`，60 秒，A 首次到达供应商后收到 503 | B/C/D 各用 1 次，C 再查被拒，此时总量已用 4。A 重试成功，再查被拒。共 5 次尝试。 |
| `early`，60 秒，A 最先来 | A 用 3 次后遇到单店上限，B、C 各一次，D 遇到账号上限。 |
| `all`，60 秒，单独将总量和保底都设为 2 | B 首次被拒，没有创建计数或改写截止时间。A 用 1 次后，B 仍不能借用剩下的 1 次。 |
| `cutover`，5 秒，v2 切换 v3 | 旧窗内两种配置都停发。换窗后错误门店、错误保底数仍被拒。正确配置下 A 用 1 次，C 用 3 次，D 得 429。仅把 `shop:A` 改成 2 后 D、A 均得 503，供应商未多收。再换窗 D 得 200，总量从 1 开始。 |

保底 5 项、完整模块 24 项均通过，无跳过。完整模块包含普通固定窗、单限流器和滑动窗回归，滑动窗跨界用例沿用默认 5 秒。仅保证同一健康存储上按本方申请时刻留出机会。未验证真实供应商收包或成功率、跨机切换、多店同时保底、提前外借或计数与校验值一起回退。

[Redisson 脚本示例](https://github.com/redisson/redisson/blob/redisson-4.8.0/redisson/src/test/java/org/redisson/RedissonScriptTest.java) · [Valkey 脚本执行](https://valkey.io/topics/eval-intro/) · [TIME](https://valkey.io/commands/time/) · [HMGET](https://valkey.io/commands/hmget/) · [PEXPIRETIME](https://valkey.io/commands/pexpiretime/)

<a id="outbound-attempt"></a>
## 供应商收到了请求，回包前断连，一次许可怎么会发出两笔？

**解决什么业务问题？** 某供应商按每次查价尝试计费。A 店先查一次建立连接，第二次请求到达供应商后，连接在响应头发出前关闭。检查网关和 Valkey 都只有两次记录，供应商却有三次，而且页面看到的是 200。只盯着 429 或脚本计数会漏掉许可后发生的第二次发送。

**建议怎么使用？** 在最后一个能控制 HTTP 发送的服务里，把申请和发送包成一次调用。针对按次收费的 GET，禁用客户端自动重试和自动跟随跳转。应用在有剩余时间且业务允许时显式重试，每次重新申请。代价是瞬时故障也可能对用户显示失败。没有出站计费约束时，可以只复用[准入逻辑](#account-and-shop)。[按业务问题比较](../../docs/scenarios/quote-request-quota.md#outbound-attempt)

### 如何接入

1. 在原 [Redisson 4.8.0 模块](pom.xml)加入 `org.apache.httpcomponents.client5:httpclient5:5.6.5`。JDK 17+，接入 [QuoteQuota](src/main/java/io/github/middlewarelab/redisson/QuoteQuota.java)、所选窗口的 Lua 资源和 [SupplierQuotes](src/main/java/io/github/middlewarelab/redisson/SupplierQuotes.java)。Redisson 的 [setRetryAttempts(0)](src/test/java/io/github/middlewarelab/redisson/ValkeyFixture.java) 只管访问额度存储，不能关闭后续 HTTP 请求的重发。
2. 以下用新建隔离账号演示。由配置方初始化 `HSET quote:policy:{vendor} rule v2:60:2:2 through 0`，自然分钟内账号和每店各最多 2 次。已有账号按[换版流程](#counter-integrity)保留原计数和截止时间。滑动窗和保底仍须各自匹配已发布策略。
3. 每个网关按供应商账号复用一个出站对象。在缓存未命中且需要查价时调用。基址来自可信配置并以 `/` 结尾。合成服务用一段门店 ID 作为相对路径。真实项目按自己的路径和响应格式适配，不要允许客户端传入供应商地址。

```java
// 初始化时创建，关闭服务时调用 quotes.close()。client 由应用另行管理。
var quota = new QuoteQuota(client, "vendor", 60, 2, 2);
var quotes = new SupplierQuotes(quota, supplierBaseUri);

// 每次需要向外询价时调用。此处不再额外调用 quota.acquire。
var reply = quotes.quote(verifiedShopId);
```

| 出现的情况 | 示例动作 | 如何处理额度 |
| --- | --- | --- |
| 本地限额用完 | 429，网关把正的 `retryAfterSeconds()` 写入 `Retry-After` | 不扣、不转发，稍后再竞争 |
| Redisson 报错 | 503，`quota unavailable` | 停止转发。存储超时时可能已经扣过，不要切到本地另开额度 |
| 已发出但响应前断连 | 502，`supplier outcome unknown` | 不退还。重新调用 `quote` 才能再发，即使切换入口也要重新申请 |
| 供应商回 307 或正文超过示例上限 | 502，不跟随跳转，不把超长正文当报价 | 保留本次用量，不复用本次许可 |
| 供应商明确回 503 | 回传该状态 | 已花一次。结合源站记录和接入点区分两种 503 |

示例关闭自动重试、重定向、认证挑战处理和 Cookie 共享。申请连接、建连、等待响应分别限 2 秒。它们不能替代[整次询价的截止时间](../../docs/scenarios/carrier-quote-deadline.md#pooled-quote)。仅处理小型 UTF-8 合成正文，最多接受 8192 字节，返回前客户端仍可能排空剩余数据。未透传上游的 `Retry-After`。示例未集成真实签名或身份凭据。

### 复现与核对

按[本机构建步骤](../valkey-client-cache/README.md#验证方法)准备 Valkey 8.1.12。仓库根目录执行以下命令，替换二进制路径。测试自动启动仅监听回环地址的临时实例和合成 HTTP 服务，无须连接现有库。

```sh
export VALKEY_SERVER=/absolute/path/to/valkey-server
./mvnw -B -ntp -f labs/redisson-shared-rate/pom.xml '-Dtest=QuoteQuotaTest#wire*' clean verify
./mvnw -B -ntp -f labs/redisson-shared-rate/pom.xml clean verify
```

2026-12-20，macOS 26.5 arm64、Maven 3.9.11、Redisson 4.8.0、Valkey 8.1.12、Apache HttpClient 5.6.5。依赖已缓存，实测命令加 `-o`。JDK 17.0.16 和 21.0.5 各跑四项 [wire 用例](src/test/java/io/github/middlewarelab/redisson/QuoteQuotaTest.java)，JDK 17.0.16 跑完整模块 28 项，均通过，无跳过。两个入口在同一个 JVM 内各持一个 Redisson 客户端，供应商先累计实收次数，再选择是否发出响应头。

| 同一断连时序 | 网关收到 | Valkey 总量 / A 店 | 供应商实收 | 第二次返回 |
| --- | ---: | ---: | ---: | --- |
| 旧出站路径，JDK 17.0.16 HTTP/1.1 GET | 2 | 2 / 2 | 3 | 200 |
| 临时副本恢复 Apache 客户端默认重试，JDK 17.0.16 | 2 | 2 / 2 | 3 | 200 |
| 修复后关闭自动重试 | 2 | 2 / 2 | 2 | 502 |

前两行是失败对照，断言期望 2 次、实际为 3 次。不能推断所有 JDK 或每次断连都会重发。另在隔离副本仅恢复自动跳转，307 之后拿到了 200，拒绝跳转断言失败。正确版本应出现以下关键行，顺序不限。

```text
WIRE loss: response=502 granted=2 supplier=2
WIRE retry: 200,502 -> explicit 200 on second gateway; B=429 granted=3 supplier=3
WIRE redirect: 307 not followed; B first reached supplier after its own grant
WIRE reply: oversized=502 then supplier=503; C=429 granted=2 supplier=2
```

在两次额度用尽的用例里，A 换入口再试被拒，供应商实收保持 2。三次额度的独立用例允许 A 显式重试一次，随后 B 被拒。在进程退出前，断言分别核对网关 `entries`、等价于 `HMGET quote:fixed:{vendor} total shop:A copy:A` 的计数和源站 `hits`。现场排查还要按账号、同一窗口和尝试号对照代理及供应商日志。授权后进程退出会少发，反向代理或请求方重试也可能再发。单跳测试未证明真实收包窗口、计费结果或跨系统恰好一次。

参考 [OpenJDK 17.0.16 的 MultiExchange](https://github.com/openjdk/jdk17u/blob/jdk-17.0.16%2B8/src/java.net.http/share/classes/jdk/internal/net/http/MultiExchange.java)、[Apache HttpClientBuilder](https://hc.apache.org/httpcomponents-client-5.6.x/current/httpclient5/apidocs/org/apache/hc/client5/http/impl/classic/HttpClientBuilder.html)、[经典客户端示例](https://hc.apache.org/httpcomponents-client-5.6.x/examples.html)和 [Valkey EVAL](https://valkey.io/commands/eval/)。

<a id="proxy-attempt"></a>
## 客户端只发一次，为什么主备供应商都记了一笔？

**解决什么业务问题？** 供应商按收到的询价 GET 计次。主站收到请求后在返回响应头前断开，备站却返回成功。一次授权、一次代理访问和最终的 200 都可能掩盖第二次上游尝试。

**建议怎么使用？** 先确认真实链路和计费方式。直连时按[客户端单次发送](#outbound-attempt)处理。若出站还经过有主备节点的 NGINX，且第二次尝试也要领额，在该计费路径的 `location` 内加入[配置片段](src/test/resources/supplier-attempt.conf)。保留应用的重试和跳转限制。允许透明切备、无需逐次授权的只读请求可以保留回退能力。

```nginx
# 放在现有的供应商代理 location 中，替换该处原有的同名指令
proxy_next_upstream off;
```

[默认条件](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_next_upstream)含 `error timeout`。此处触发切备的是读响应头时的连接错误。日志里首个 502 由代理记录，主站没有发出 HTTP 502。显式关闭后，这次请求可能直接失败。该指令只约束这一跳处理同一请求时换上游的行为，后续独立请求仍可选择其他健康节点。

### 接入与失败处理

1. 按[出站接入](#outbound-attempt)配置 [Redisson 4.8.0 和 Apache HttpClient 5.6.5](pom.xml)。仅对新建的隔离账号初始化 `HSET quote:policy:{vendor} rule v2:60:2:2 through 0`，自然分钟内账号和单店各限两次。既有账号保留账本，不能重置用量。
2. 把 [SupplierQuotes](src/main/java/io/github/middlewarelab/redisson/SupplierQuotes.java) 的可信基址指向代理。各入口传入已认证的门店，每次 `quote` 内只申请一次。[Lua 脚本](src/main/resources/quote-quota.lua)在 Valkey 里同时核对账号和店铺。切换应用实例或并发抢最后一份时仍共用该账号，不能绕过准入直试备站。
3. 收到代理 502 时保留原扣次，不能凭错误页认定主站没收到。只有业务允许重复计费且仍有时间时才再次调用 `quote`。限额用完按 429 的等待时间再竞争，策略缺失则停止转发并核对持久策略和现有计数，勿自行补发。涉及扣款等有副作用的操作另需上游幂等或查单。
4. 对照[上游地址和状态序列](https://nginx.org/en/docs/http/ngx_http_upstream_module.html#var_upstream_addr)、授权记录和供应商独立接收凭证。仅有代理日志时无法证明对方入账多少。排查时还要检查其他代理、内部跳转和应用外层重试。

### 复现与核对

在仓库根目录使用 JDK 17 或 21，指定两个本机二进制文件的绝对路径。[联调用例](src/test/java/io/github/middlewarelab/redisson/ProxyQuotaIT.java)分别启动临时单节点、一个前台 NGINX 进程和两个合成 HTTP 服务，均监听回环地址。临时前缀隔离配置、日志和[临时文件](https://nginx.org/en/docs/http/ngx_http_core_module.html#client_body_temp_path)，使用包含默认代理、FastCGI、uWSGI 和 SCGI 模块的构建。[Valkey 测试夹具](src/test/java/io/github/middlewarelab/redisson/ValkeyFixture.java)在写策略前核对 [INFO server](https://valkey.io/commands/info/) 的进程号。无需配置已有实例。

```sh
export VALKEY_SERVER=/absolute/path/to/valkey-server
export NGINX_BIN=/absolute/path/to/nginx
./mvnw -B -ntp -f labs/redisson-shared-rate/pom.xml -Dtest=ProxyQuotaIT clean verify
./mvnw -B -ntp -f labs/redisson-shared-rate/pom.xml clean verify
```

第一条 Maven 命令显式选择代理联调。第二条仅跑原模块的常规测试。依赖已缓存时两条均可加 `-o`。本次从 Valkey 8.1.12 源码目录执行 `make -C src -j3 MALLOC=libc BUILD_TLS=no OPT=-O1 valkey-server`，从 NGINX `release-1.28.0` 源码目录执行 `auto/configure --without-http_rewrite_module --without-http_gzip_module && make -j3`，分别使用 `src/valkey-server` 和 `objs/nginx`，无需全局安装。

2026-12-21，macOS 26.5 arm64、Maven 3.9.11、Valkey 8.1.12、NGINX 1.28.0，JDK 17.0.16 和 21.0.5 各通过两个联调用例。JDK 17.0.16 常规回归 28 项通过。按下列两行核对输出，顺序不限。

```text
PROXY default grants=1 proxy=1 primary=1 backup=1 status=200
PROXY off grants=2 proxy=2 primary=2 backup=0 status=502,200,429,429,503
```

- 默认组只有一条访问，`$upstream_status` 为 `502, 200`，两个地址依次对应主、备，各收到一次 `/A`。Valkey 的 `total`、`shop:A` 与 `copy:A` 都是 1。
- 关闭切备组第一次只到主站，返回 502 时三项仍为 1。另一客户端重新领额后成功，三项变为 2。A 店和 B 店分别被门店、账号上限拒绝，再移除测试策略得到 503。后三次完整计数哈希保持不变，日志总共两条，每条只有一个地址。
- 为便于核对，夹具用 `max_fails=0` 让下一次独立请求仍选主站。两个客户端在同一 JVM，未验跨机故障切换、多层代理、真实计费、供应商按请求号去重或按实际收包时间严格限额。

[NGINX 上游处理源码](https://github.com/nginx/nginx/blob/release-1.28.0/src/http/ngx_http_upstream.c) · [官方切备测试](https://github.com/nginx/nginx-tests/blob/master/proxy_next_upstream.t) · [Valkey 版本](https://github.com/valkey-io/valkey/blob/8.1.12/src/version.h) · [EVAL](https://valkey.io/commands/eval/) · [Redisson 脚本测试](https://github.com/redisson/redisson/blob/redisson-4.8.0/redisson/src/test/java/org/redisson/RedissonScriptTest.java) · [HttpClientBuilder](https://hc.apache.org/httpcomponents-client-5.6.x/current/httpclient5/apidocs/org/apache/hc/client5/http/impl/classic/HttpClientBuilder.html)
