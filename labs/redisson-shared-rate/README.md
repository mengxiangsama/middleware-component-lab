# Redisson + Valkey 跨实例共享报价接口额度

只有账号总额时用下面的单限流器。需要同时限制每店和总量时，按[整分钟](#account-and-shop)或[任意连续 60 秒](#rolling-quota)选择。[按报价场景比较方案](../../docs/scenarios/quote-request-quota.md)。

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

只有 `ALLOW` 可以发出请求。`SHOP_LIMIT` 和 `ACCOUNT_LIMIT` 返回 429，用 `retryAfterSeconds()` 填写 `Retry-After`。两者都超限时先报门店。额度服务异常停止转发，示例返回 503。[回环 HTTP 接入和逐项断言](src/test/java/io/github/middlewarelab/redisson/QuoteQuotaTest.java)展示了三种路径。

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
- 固定窗口两侧可以连续突发。服务端时钟偏差、网络在途或底层自动重传都可能让供应商实际接收次数与准入窗口不同。本方按任意连续 60 秒准入可改用[滑动窗口](#rolling-quota)，门店保底仍需额外策略。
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

日志核对 `ROLLING boundary`、`ROLLING race` 以及完整模块 `Tests run: 19, Failures: 0, Errors: 0, Skipped: 0`。仅单限流器旧用例跨两个 JVM。滑动窗按本方许可时间计算，不保证供应商实际收包间隔或门店保底份额。未验证真实计费、系统时钟前跳、全库回档、集群切换和高并发容量。

参考 [Valkey TIME](https://valkey.io/commands/time/)、[脚本执行与阻塞](https://valkey.io/topics/programmability/)、[HSET](https://valkey.io/commands/hset/) 和 [Redisson 脚本示例](https://github.com/redisson/redisson/blob/redisson-4.8.0/redisson/src/test/java/org/redisson/RedissonScriptTest.java)。
