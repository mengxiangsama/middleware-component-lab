# 多个报价入口共用供应商额度，怎样防止一家店用完全部次数？

**解决什么业务问题？** 每个整分钟，同一供应商账号最多查 3 次，每店最多查 2 次。A 店换个应用实例仍只能用两次。A 超额被拒时，B 应能用掉剩余的一次。总额用完后，C 的尝试不能增加它的用量。

**建议怎么使用？** 如果两级上限都约束每次发往供应商的请求，在出站前用一次共享判断，全部满足才同时计数。仅按店保护本地服务时，用独立令牌桶即可。先问清楚额度属于哪个账号、按自然分钟还是任意连续 60 秒统计，以及失败尝试是否计费。

| 已有条件 | 选型与取舍 |
| --- | --- |
| 单进程承运商询价允许短暂排队，还要给响应留时间 | [Go 本地预约](#quote-dispatch)，按账号复用令牌桶，不提供跨实例配额或门店保底。 |
| 多个入口共用供应商账号，要求固定窗口内同时检查总量和单店上限 | [Redisson + Valkey 双层限流](../../labs/redisson-shared-rate/README.md#account-and-shop)。拒绝时两边都不扣，需要共享存储、准确时钟和统一策略。门店上限不能保证每家都有保底份额。 |
| 准入没有超限，供应商却多收到一次请求 | [授权后的单次发送](#outbound-attempt)。限制底层 HTTP 重发。应用要重试时重新申请，断连可能拿不到报价。 |
| 客户端已关重试，代理只记一次成功，主备却分别计次 | [核对 NGINX 切备](#proxy-attempt)。按尝试收费时关闭该路径的透明切换，显式重试再申请。 |
| 一个账号要让指定门店晚到时也有机会查价 | [固定窗为一家店保底](#reserved-shop)。只保留它尚未使用的次数。未用的份额会闲置，不能保证成功报价。 |
| 账号和门店均按本方任意连续 60 秒限次 | [共享滑动窗口](#rolling-quota)逐次到期，不会在跨分钟时清空用量。适合每个账号配额较小的情况，需保存并遍历最近的授权。 |
| 本方连续窗口内要给多家签约店分别留出询价次数 | [滑动窗多店保底](#rolling-reserved)按每家尚未使用的次数预留，放弃提前出借。 |
| 只需要各实例共用一个总量 | [同名 RRateLimiter](../../labs/redisson-shared-rate/src/test/java/io/github/middlewarelab/redisson/SharedRateTest.java) 使用 `OVERALL`，初始化后共享许可。无需自己维护两级计数，未证明按供应商整分钟重置。 |
| 结算只读询价收到 503，担心退避时名额被抢 | [按原截止时间重新领额](carrier-quote-deadline.md#budgeted-retry)。单 JVM 独占账号，在连接可用后再扣 Bucket4j 令牌。跨入口共享计数的方案仍见上方。 |
| 单个 Java 进程按店限流，需要随时间补充令牌 | [Bucket4j](../../labs/bucket4j-http-quota/README.md) 可返回 429 和等待秒数。每个进程各有余额，扩容会增加合计可用量。 |
| 商户共用出口 IP，需要在代理层隔离流量 | [HAProxy 商户限流](../../labs/haproxy-merchant-rate/README.md) 按认证所得商户统计请求速率。单网关实验未验证多网关合计或供应商总量。 |

<a id="reserved-shop"></a>
## 一分钟五次查价，能让晚来的签约店至少用上两次吗？

**解决什么业务问题？** 同一账号每个自然分钟最多发出 5 次询价，每店最多 3 次。即使每店都遵守上限，B 和 C 也能先后取走 3 次和 2 次，A 就没有机会了。合同要求给 A 的是两次出站机会。若要求两次**成功报价**，还要解决供应商故障和响应时限，本例不能承诺。

**建议怎么使用？** 仅当允许空置这两次机会时，在所有报价入口采用同一条固定窗保底规则。用 [QuoteQuota.reserved](../../labs/redisson-shared-rate/src/main/java/io/github/middlewarelab/redisson/QuoteQuota.java) 在实际向供应商发请求前申请。Redisson 将可信门店 ID 和配置交给 [Valkey 脚本](../../labs/redisson-shared-rate/src/main/resources/quote-quota.lua)，一次检查两级上限和 A 尚未用掉的保底。无保底约定时继续使用普通固定窗，提高共享额度利用率。

- A 没来时，其他店合计最多用 3 次。用完公共部分后，即使账号还有余量，它们也会收到 429。A 用掉 1 次，只需再留 1 次。A 先到时还可以竞争第 3 次。
- A 的请求到达供应商后返回 503 仍花掉一次，重试重新申请。额度服务自己返回 503 时停止转发，先查规则和计数。不要给其他入口另开一份预算。
- 多店按连续窗口保底见[独立的滑动窗方案](#rolling-reserved)。固定窗多店保底和未用份额提前出借尚无实测。先确认时间口径、指定门店、允许空置的次数和失败计费规则。

[依赖、初始化、换版和实测命令](../../labs/redisson-shared-rate/README.md#reserved-shop) · [双入口 HTTP 断言](../../labs/redisson-shared-rate/src/test/java/io/github/middlewarelab/redisson/QuoteQuotaTest.java)。2026-12-20，Redisson 4.8.0 和单节点 Valkey 8.1.12 实测，60 秒窗内普通门店并发 12 次放行 3 次，晚到的 A 再获 2 次。另用 5 秒窗实测换版和保底店计数损坏后的恢复。使用本机合成供应商，未接真实账单。

<a id="rolling-reserved"></a>
## 任意连续 60 秒，怎样同时给两个签约店保留询价机会？

**只有合同按本方出站许可计时，并允许未用份额闲置时，才建议预留。** 例如账号限 5 次、每店限 3 次，A 店保 2 次，B 店保 1 次。只用[滑动窗上限](#rolling-quota)，C 和 D 可能先拿完 5 次。若按自然分钟且只保一家，选[固定窗单店保底](#reserved-shop)。按供应商实际收包或成功报价计费时，还需对方的独立记录。

- 所有入口共用一个账号策略，按可信门店身份调用 [QuoteQuota.rollingReserved](../../labs/redisson-shared-rate/src/main/java/io/github/middlewarelab/redisson/QuoteQuota.java)。Redisson 把整套分配交给 [Valkey 脚本](../../labs/redisson-shared-rate/src/main/resources/quote-rolling.lua)。每次核对单店上限、有效尝试和两店还没用的保底。A、B 都没来时，普通店合计只能先用 2 次。
- 若 A 已用 2 次，最早那笔过期只恢复 A 的机会。若 A 已用 3 次，最早那笔过期能腾出公共余额。被拒时按本店的 `Retry-After` 再竞争。每次实际重试都要重新领额，供应商返回 503 仍计一次。策略分配错版或存储异常时停止转发，不能删历史重开。
- 从仓库根指定 `VALKEY_SERVER` 后，运行 `./mvnw -B -ntp -f labs/redisson-shared-rate/pom.xml -Dquote.rolling.realMinute=true '-Dtest=QuoteQuotaTest#protected*' clean verify`。见[依赖、发布与实测记录](../../labs/redisson-shared-rate/README.md#rolling-reserved)、[双入口 HTTP 断言](../../labs/redisson-shared-rate/src/test/java/io/github/middlewarelab/redisson/QuoteQuotaTest.java)与[可行顺序枚举](../../labs/redisson-shared-rate/src/test/java/io/github/middlewarelab/redisson/RollingReservationTest.java)。

2026-12-23 在 macOS arm64、JDK 21.0.5、Redisson 4.8.0、Valkey 8.1.12、HttpClient 5.6.5 上实测。两个入口同一 JVM，合成供应商共收到 5 次，普通店先抢 8 次只通过 2 次，晚到的 A 用 2 次、B 用 1 次。另一组真实 60 秒窗口内，A 和 D 分别收到等待 30 秒和 60 秒的提示。未接真实供应商账单，未验跨机切换、提前出借或成功率保证。

<a id="rolling-quota"></a>
## 供应商按任意连续 60 秒限次，怎么避免跨整分钟连发两轮？

**先确认计时点。** 若约束的是本方出站准入，且账号额度很小，可按供应商账号保留最近 60 秒的每次许可，在一次脚本里同时核对总量和门店用量。每次许可独立到期。若按自然分钟刷新，用下方固定窗口更省空间。若按供应商实际收包时刻结算，网络在途和重试会改变间距，库内没有严格收包保障或按账单自动退额的实测。若按本方许可时间给指定店保底，见[滑动窗多店保底](#rolling-reserved)。

以任意 60 秒内账号 3 次、单店 2 次为例。先 B 一次、再 A 两次。跨整分钟后两店的次数仍在，A 和新店 C 都会收到 429。B 那次先满 60 秒，C 可以申请，A 仍然需要等自己的用量到期。A 的 `Retry-After` 要等到两级都有空位，返回值向上取整，重试仍需竞争。拒绝不增加用量，策略或历史异常返回 503 并停止转发。

在实际访问供应商前调用 [QuoteQuota.rolling](../../labs/redisson-shared-rate/src/main/java/io/github/middlewarelab/redisson/QuoteQuota.java)。所有入口用同一账号策略和同一 Valkey 库。[滑动窗口脚本](../../labs/redisson-shared-rate/src/main/resources/quote-rolling.lua)以服务端时间计次，单账号上限 256 次，每次检查整段历史。原固定窗与新规则必须协调切换。见[初始化、运行、重试与恢复](../../labs/redisson-shared-rate/README.md#rolling-quota)及[双入口 HTTP 测试](../../labs/redisson-shared-rate/src/test/java/io/github/middlewarelab/redisson/QuoteQuotaTest.java)。

2026-12-19，Redisson 4.8.0 与单节点 Valkey 8.1.12 联调。真实 60 秒跨整分钟时，固定窗对照账号已获准，滑动窗 A 和 C 仍分别等待 44 秒和 19 秒。独立的 60 秒并发用例中，16 次请求放行 5 次，每店最多 2 次。使用同一 JVM 内两个独立客户端和本机合成供应商，未接真实计费或多机切换。


## 固定窗口在哪里接入

1. 配置方预先发布账号的规则。当前示例使用 `v2:60:3:2`，已有账号先看[计数字段校验与换版](#counter-integrity)。报价服务复用 Redisson 客户端，按供应商账号初始化 [QuoteQuota](../../labs/redisson-shared-rate/src/main/java/io/github/middlewarelab/redisson/QuoteQuota.java)。从可信身份取门店，在缓存未命中、确需向外查询时申请一次。
2. [Lua 脚本](../../labs/redisson-shared-rate/src/main/resources/quote-quota.lua) 用 Valkey 时间算出固定窗口，核对当前规则和已开启窗口的截止时间，一次读取总量和单店用量。先取一个许可再取另一个会在第二步失败时白扣，无论顺序如何。
3. 获准才调用。超限返回 429 和向上取整的等待秒数，等到再试时仍需重新竞争。配置不符、共享存储不可用或本窗计数异常时停止转发，返回 503。供应商已收到请求但返回 503 时仍算一次。授权后进程退出可能少用一次，不盲目退还。
4. 本例只控制发出前的准入。若供应商按实际接收时刻、任意连续窗口或特定时区结算，要先核对时钟、网络延迟和窗口边界。不能据此保证供应商永不返回 429。

## 固定窗口与替代方案的运行核对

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

<a id="outbound-attempt"></a>
## 额度只扣两次，为什么供应商收到了三次询价？

**解决什么业务问题？** 店 A 发出两次 GET。第二次供应商收到请求就断开，客户端自动补发，应用最后拿到 200。此时入口请求数和共享授权数都为 2，供应商实收却为 3。再收紧门店限额也挡不住许可之后的重发。

**建议怎么使用？** 若按上游收到的每次尝试计费，把领额与单次发送放到[同一个出站方法](../../labs/redisson-shared-rate/src/main/java/io/github/middlewarelab/redisson/SupplierQuotes.java)里。这里用 Apache HttpClient 5 关闭自动重试、重定向和认证挑战重发，代价是断连时可能少拿一次报价。只做入口保护、没有外部调用时仍可单用上方限流器。若关心的是排队到超时，另看[结算询价截止时间](carrier-quote-deadline.md#pooled-quote)。

- 先选固定窗、滑动窗或保底策略。将策略对象交给 `SupplierQuotes`，每次调用 `quote(verifiedShopId)` 内部申请一次，外面不要再领。只有放行才访问供应商。门店身份取自已验证上下文。
- 断连返回 502，保留已用次数。允许再试且还有时间时，再调用一次走完整准入流程。换入口仍用同一账号。额度用完返回 429，额度存储异常返回 503 并停止转发。供应商本身返回 503 则已经占用一次。
- [依赖](../../labs/redisson-shared-rate/pom.xml) · [断连、跨入口重试与重定向断言](../../labs/redisson-shared-rate/src/test/java/io/github/middlewarelab/redisson/QuoteQuotaTest.java) · [复现命令和三处计数](../../labs/redisson-shared-rate/README.md#outbound-attempt)。2026-12-20，macOS arm64、Redisson 4.8.0、Valkey 8.1.12、HttpClient 5.6.5。JDK 17.0.16 复现原路径多发，修复后在 JDK 17.0.16 和 21.0.5 都只收到两次。合成供应商与两个入口同机直连，未验代理重试、真实账单或按请求号去重。

<a id="proxy-attempt"></a>
## 客户端已关重试，为什么询价主备各收到一笔？

**解决什么业务问题？** 门店只占用一次共享额度，代理也只记了一条 200，供应商主站和备站却都收到了询价。主站收到后在响应头之前断开，NGINX 默认可能把同一个 GET 再交给备站。先把一条访问中的上游地址、状态序列和供应商实收记录对齐。

**建议怎么使用？** 按每次尝试收费且出站经过 NGINX 主备时，在[客户端限制重发](#outbound-attempt)的基础上，仅在计费路径的 `location` 加入[关闭切备的配置](../../labs/redisson-shared-rate/src/test/resources/supplier-attempt.conf)。代价是这次断连会直接失败。直连只需查客户端。若允许额外尝试、优先拿到结果，可考虑[有界只读回退](../../labs/nginx-stock-read-fallback/README.md)，库存实验不验证询价扣次。

- [SupplierQuotes](../../labs/redisson-shared-rate/src/main/java/io/github/middlewarelab/redisson/SupplierQuotes.java) 指向代理。两个入口共用账号和固定窗策略，Redisson 调 Valkey 脚本同时核对总量与单店额度。502 后不退额，允许再试且有剩余时间时，换入口也要重新调用 `quote`。429 等待额度恢复，策略缺失的 503 须核对配置后再开放。
- [依赖、命令、日志与证据](../../labs/redisson-shared-rate/README.md#proxy-attempt) · [主备接收与共享计数断言](../../labs/redisson-shared-rate/src/test/java/io/github/middlewarelab/redisson/ProxyQuotaIT.java)。仓库根目录设置 `NGINX_BIN` 和 `VALKEY_SERVER` 后运行 `./mvnw -B -ntp -f labs/redisson-shared-rate/pom.xml -Dtest=ProxyQuotaIT clean verify`。
- 2026-12-21，macOS arm64，JDK 17.0.16 / 21.0.5、Redisson 4.8.0、Valkey 8.1.12、HttpClient 5.6.5、NGINX 1.28.0。默认一次授权得到一条 `502, 200` 上游序列，主备各收一次。关闭切备后，两次授权对应两条独立访问，先 502 再 200。随后两次 429 及一次缺策略 503 均未进入代理。仅验同 JVM 两个客户端、一跳代理和回环合成主备，未验证真实账单、多级重试或按收包时刻严格限额。

<a id="quote-dispatch"></a>
### 承运商询价排队超时，还要发出请求吗？

单进程只读询价在出站前用 [DispatchQuote](../../labs/go-rate-carrier-reservations/dispatch.go) 先扣除响应预算，再申请预约。取消时尽早归还，发出后超时不返还额度，重试重新准入。跨实例按账号计费仍需上面的共享限流。2026-12-30 Go 1.24.2、x/time v0.14.0 [实测](../../labs/go-rate-carrier-reservations/dispatch_test.go)预算不足和排队取消均未发出请求，下一笔回环 HTTP 收到 1250 分。见[接入、命令和证据](../../labs/go-rate-carrier-reservations/README.md#dispatch)。未验供应商计费。
