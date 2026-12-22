# 结算页同时向多家承运商询运费，怎样避免一家卡住所有报价？

**解决什么业务问题？** A 的老请求一直没回，新的报价在排队。顾客等到超时后，过期的询价还会发给 A。希望 B 的有效报价仍可选，A 的过期任务不再发出，后续询价能恢复。

**建议怎么使用？** 先问是同一包裹可任选一家，还是拆成两仓都必须报价。后者直接看[两仓运费合计](#required-quotes)。对于可替代的线路，再确定能不能排队。能直接拒绝时，用每家一个信号量最简单。阻塞调用需要独立工作线程、业务能容忍短队列时，用每家一个有界池，让排队和读取正文共用结算截止时间。只给等待结果的 future 设置超时，已经进队的任务仍可能执行。

| 瓶颈和选择条件 | 已有方案 | 代价和边界 |
| --- | --- | --- |
| 拆单两仓都发货，缺一笔就不能报价 | [Go errgroup 两仓合计](#required-quotes) | 缺价拒收，显式零元可用。任一仓失败会放弃本次合计 |
| 两笔运费复用同一连接，只想取消旧询价 | [HTTP/2 两跳并发取消](#http2-isolation) | 两仓按询价分组，适用于直连 |
| 两笔询价经过 Go 代理，或已读到金额却断流 | [三跳 HTTP/2 询价](#http2-proxy) | 保留另一笔，区分代理和结算的 504 与 502，读失败即拒收 |
| 调用端放弃后两仓仍在跑，或代理和上游都记 504 | [经 NGINX 取消与超时判别](#proxy-abort) | 检查每一跳的取消和截止时间。代理断开无法撤回计费 |
| 结算只需首个符合条件的报价 | [JDK CompletableFuture 首个有效](#first-valid-quote) | 先失败不拦其他路线；不比较最低价，不保证取消在途 |
| 同一只读询价合并后允许新一轮 | [旧回包按登记对象清理](#retired-quote-callback) | 单进程实测，避免旧回包把第 2 次从在途表删掉；不等同上游撤单 |
| 已有调用线程，不希望等空位 | [Resilience4j 信号量](../../labs/resilience4j-shipping-bulkheads/README.md)，满了当场拒绝 | 占用调用线程，按进程计数，不负责控制整页时长 |
| 需要专用线程，允许等一个位置 | [Resilience4j 有界线程池与询价截止时间](../../labs/resilience4j-thread-pool-shipments/README.md) | 每家维护独立池。过期任务出队前仍占槽，已发送的请求可能被处理 |
| 同号 503 后多发、排完队又等连接或响应持续滴流 | [Apache 连接池与 Resilience4j 有界池联调](#pooled-quote) | 关闭自动重试，按原截止时间取消。单条线路可能少一次恢复机会 |
| 各家共用 HTTP 客户端，等的是可用连接 | [Apache HttpClient 5 路由连接池](../../labs/httpclient5-carrier-route-pool/README.md) | 每路由和全局同时设上限，同一主机端口下不同路径可能共享路由。单靠它无法跳过过期任务 |
| 503 明确允许等待后再问，可接受两次计费 | [按剩余时间与账号令牌补查一次](#budgeted-retry) | 退避释放线程和连接，唤醒仍需竞争。只适用于单 JVM 独占本地额度 |
| 需要限制重试的总耗时 | [Failsafe 策略顺序](../../labs/failsafe-carrier-time-budget/README.md) | 外层超时覆盖重试和等待，内层超时会给下一次尝试重新计时。没有验证与上述线程池组合 |

## 可替代线路的排队控制接在哪里

1. 在结算服务的运费查询入口创建一次 `Deadline`。用可信的承运商配置复用各自客户端、线程池和 HTTP 连接。最小依赖见 [POM](../../labs/resilience4j-thread-pool-shipments/pom.xml)。
2. [CarrierQuoteClient.requestAll](../../labs/resilience4j-thread-pool-shipments/src/main/java/io/github/middlewarelab/threadbulkhead/CarrierQuoteClient.java) 先提交所有线路，单路拒绝不会打断剩余提交。按承运商分别接收结果。A 失败时仍可选 B 的 2200 分。两路都失败应提示暂时无法估算，禁止把错误折算为免运费。
3. 出队时复核剩余时间和调用方取消状态。发出后等待完整正文也消耗同一预算，到期尝试取消，在途请求可能已送达。超时后不要把旧结果填给下一次结算。仅对仍在预算内、允许重试的只读请求考虑有限重试，并确认对方如何计费。默认客户端不自动重试。显式补查见[退避后重新准入](#budgeted-retry)。
4. 需要按供应商账号和门店跨实例限制次数，另查[共享额度](quote-request-quota.md)。已经创建运单却没收到应答，转到[快递下单结果未知](carrier-create-unknown.md)按原号查单。不要用重新询价的策略重建运单。

## 排队、连接池与重试的复现和证据

从仓库根目录用 JDK 17 和 Maven Wrapper 执行。2026-12-19 在 macOS 26.5 arm64、Maven 3.9.11、OpenJDK 17.0.16 上分别验证。第一条还在 OpenJDK 21.0.5 上复验。

```sh
./mvnw -B -ntp -f labs/resilience4j-thread-pool-shipments/pom.xml clean verify
./mvnw -B -ntp -f labs/resilience4j-shipping-bulkheads/pom.xml clean test
./mvnw -B -ntp -f labs/httpclient5-carrier-route-pool/pom.xml clean test
./mvnw -B -ntp -f labs/failsafe-carrier-time-budget/pom.xml clean test
```

- **Resilience4j 2.4.0 有界池**。[HTTP 测试](../../labs/resilience4j-thread-pool-shipments/src/test/java/io/github/middlewarelab/threadbulkhead/CarrierQuoteClientTest.java)中只给 future 设置超时，A 收到 S101、S102。改为出队复核后，A 只收到 S101、S104，B 收到 S102。另验 A 满时 B 仍响应、主动取消、503 和正文只返回首字节时恢复。加上[原排队测试](../../labs/resilience4j-thread-pool-shipments/src/test/java/io/github/middlewarelab/threadbulkhead/ShipmentQuoteBulkheadTest.java)，两个 JDK 各通过 8 项。
- **Resilience4j 2.4.0 信号量**。[同步客户端](../../labs/resilience4j-shipping-bulkheads/src/main/java/io/github/middlewarelab/bulkhead/ShippingQuotes.java)与[双端点测试](../../labs/resilience4j-shipping-bulkheads/src/test/java/io/github/middlewarelab/bulkhead/ShippingQuotesTest.java)验证 A 忙时本实例不多发，B 可用，另一份注册表仍能访问 A，503 后许可归还。
- **HttpClient 5.6.5**。[路由测试](../../labs/httpclient5-carrier-route-pool/src/test/java/io/github/middlewarelab/httpclientpool/CarrierRoutePoolTest.java)用两个回环端口，东仓一条租用、一条等待时西仓先返回，随后东仓等待清零。
- **Failsafe 3.3.2**。[可中断夹具](../../labs/failsafe-carrier-time-budget/src/test/java/io/github/middlewarelab/failsafe/CarrierQuoteTimeBudgetTest.java)验证 400 毫秒总预算仅尝试一次，单次预算模式下等待 700 毫秒后第二次成功。该项没有 HTTP 请求。

上述 HTTP 端点使用合成数据。未验证真实承运商、页面渲染、跨机故障或收费。详见[维护记录](../maintenance-log.md)和[上游隔离配置](https://resilience4j.readme.io/docs/bulkhead)。

<a id="budgeted-retry"></a>

## 承运商说一秒后再问，这次结算还能补查一次吗？

**解决什么业务问题？** 首次只读询价收到 503。等完 `Retry-After`，下一位顾客可能已用掉最后一次额度。补查还要重新排队、等连接、读完整报价，顾客也可能已离开。

**建议怎么使用？** 默认沿用[只发一次](#pooled-quote)。若同一账号由一个 JVM 独占、供应商明确允许再查且业务接受两次计费，可选[限一次补查](../../labs/resilience4j-thread-pool-shipments/README.md#budgeted-retry)。假设最少要留 1.5 秒，剩 4 秒而对方要求等 3 秒，直接放弃该路。可替代线路用另一家有效价，拆仓缺价则[拒绝合计](#required-quotes)。下单收不到回执要[按原号查单](carrier-create-unknown.md)。

- [结算入口](../../labs/resilience4j-thread-pool-shipments/src/main/java/io/github/middlewarelab/threadbulkhead/CarrierQuoteClient.java)沿用第一次的截止时间。[重试策略](../../labs/resilience4j-thread-pool-shipments/src/main/java/io/github/middlewarelab/threadbulkhead/BudgetedQuoteRetry.java)只接受一次明确的正整秒等待提示。退避时不占用 Resilience4j 的工作线程或 HTTP 连接。再入队也可能被拒。
- [Apache 发送检查](../../labs/resilience4j-thread-pool-shipments/src/main/java/io/github/middlewarelab/threadbulkhead/ApacheQuoteTransport.java)在租到连接后复核取消和时间，再从同一 Bucket4j 桶扣一次。失败不退，已发请求不能撤回。按账号跨实例限次另看[共享额度](quote-request-quota.md)，本例未与该路径联调。
- 按[依赖](../../labs/resilience4j-thread-pool-shipments/pom.xml)在仓库根执行 `./mvnw -B -ntp -f labs/resilience4j-thread-pool-shipments/pom.xml clean verify`。[回环断言](../../labs/resilience4j-thread-pool-shipments/src/test/java/io/github/middlewarelab/threadbulkhead/BudgetedQuoteRetryTest.java)实测 3 个令牌时新单先得 1750 分，原单补查得 1850 分。2 个令牌时只到达两笔，原单没有再发。2026-12-20，macOS arm64、JDK 17 和 21、Resilience4j 2.4.0、HttpClient 5.6.5、Bucket4j 8.23.0。未测真实承运商、计费或浏览器断开。

<a id="pooled-quote"></a>

## 结算只提交一次询价，为什么承运商在页面超时后又收到一次？

**解决什么问题？** 先按询价号数上游请求。第一次返回 503，随后同号再到，可能是 HTTP 客户端自动重试。若一直没到过，先看工作队列与路由等待数。排完工作队列仍可能等不到连接。只给页面的 future 设超时，底层操作仍能继续。

**建议怎么使用？** 已有 Apache HttpClient 5、允许短队列且重复请求会占额度时，在承运商客户端关闭自动重试和重定向。每家独立有界线程池，连接池同时限制总数和每路由数量。沿用一次结算的截止时间，出队后按剩余时间租连接，另定时取消该请求，防止连续小块正文长期占住工作线程。代价是放弃部分可恢复的瞬时失败。B 能独立承运才可直接用 B 的报价，拆单则看[缺一不可](#required-quotes)。

[入口和截止时间](../../labs/resilience4j-thread-pool-shipments/src/main/java/io/github/middlewarelab/threadbulkhead/CarrierQuoteClient.java) · [Apache 适配器](../../labs/resilience4j-thread-pool-shipments/src/main/java/io/github/middlewarelab/threadbulkhead/ApacheQuoteTransport.java) · [回环测试](../../labs/resilience4j-thread-pool-shipments/src/test/java/io/github/middlewarelab/threadbulkhead/ApacheQuoteTransportTest.java) · [配置、命令和证据](../../labs/resilience4j-thread-pool-shipments/README.md#apache-transport)。2026-12-20，macOS arm64、JDK 17.0.16 与 21.0.5、Resilience4j 2.4.0 和 Apache HttpClient 5.6.5。默认重试对照中 A 先回 503 再回 200。关闭后 A 只收到一次，B 报 2200 分。另验 A 两笔等连接超时均未送达，持续小块响应超时后新单得到 1850 分。仅本机 HTTP 合成报价，取消不保证撤回在途请求，未验外部收费或业务退避重试。

<a id="required-quotes"></a>

## 拆单两仓运费缺一不可，西仓返回 200 却没报金额怎么办？

东仓和西仓各发一个包裹，必须两笔金额都明确才能合计。只收到东仓 4900 分和西仓 `{}` 应整单拒绝报价。西仓明确给出 `{"cents":0}` 才能合计 4900 分。若同一包裹可任选一家，改看[首个有效报价](#first-valid-quote)。按承运商隔离线程能防止相互挤占，但不能证明金额齐全。

在 Go 结算服务的 [HTTP 入口](../../labs/go-errgroup-warehouse-cancel/checkout.go)用调用方上下文派生本次预算。[并行查仓与金额校验](../../labs/go-errgroup-warehouse-cancel/quotes.go)等完整正文，任一路无效都取消同组其余请求。缺价返回 502，预算耗尽返回 504。仅对可重复的只读操作重新询价，旧请求取消无法撤销已经发生的计费。

2026-12-20，macOS 26.5 arm64、Go 1.26.11、x/sync v0.25.0。[回环 HTTP 测试](../../labs/go-errgroup-warehouse-cancel/checkout_test.go)验证调用方直连 TCP 断开后，两仓都观察到取消。并发询价及后续重查各得 10100 分。未验证浏览器经代理断开、跨机超时或收费。见[依赖、运行命令与逐项证据](../../labs/go-errgroup-warehouse-cancel/README.md#required-quotes)。

<a id="http2-isolation"></a>

## 共用 HTTP/2 连接，取消旧的两仓询价会影响另一笔结算吗？

**解决什么业务问题？** 顾客换了收货地址，旧询价还占着东西两仓。另一笔有效询价也在同一连接上等待。直接关闭连接可能中断其他请求，单看重查成功又不能排除客户端已经重连。

**建议怎么使用？** 当两个仓都必须报价、同一服务通过 HTTP/2 并发处理多笔结算时，复用客户端，每笔询价单独派生取消信号和截止时间。调用端只取消过期请求。[结算入口](../../labs/go-errgroup-warehouse-cancel/checkout.go)从入站请求取上下文，[并查两仓](../../labs/go-errgroup-warehouse-cancel/quotes.go)只在本次询价内共享取消。缺价就返回 502，拒绝部分金额。一次询价结束后，其他询价仍可继续。

若只是普通直连缺价或超时，先查[两仓必齐](#required-quotes)，无需为此强制升级协议。经过反向代理时逐跳验证，见[Go 三跳 HTTP/2](#http2-proxy)和[NGINX 的 HTTP/1.1 对照](#proxy-abort)。任选一家即可时优先比较[首个有效报价](#first-valid-quote)。新询价要按最新履约计划发起，旧响应应按请求版本丢弃。取消不能保证免计费。

从仓库根用 Go 1.26 和 x/sync v0.25.0 运行[同连接验收](../../labs/go-errgroup-warehouse-cancel/http2_test.go)。

```sh
go -C labs/go-errgroup-warehouse-cancel test -count=1 -v -run '^TestHTTP2QuoteIsolation$' .
```

[调用步骤、输出与重连对照](../../labs/go-errgroup-warehouse-cancel/README.md#http2-isolation)。2026-12-21，macOS arm64、Go 1.26.11。真实 TLS 回环，调用端到结算、结算到同一仓库网关各一条 HTTP/2 连接。旧询价主动取消或西仓缺价，另一笔都返回 10100 分，重查 5300 分。未验证浏览器、HTTP/2 代理或实际承运商。

<a id="http2-proxy"></a>

## 换地址取消旧运费，经过 HTTP/2 反向代理会不会中断另一笔结算？

**解决什么业务问题？** 两笔结算复用连接，四个仓库请求都在途。旧询价取消后，另一笔仍须拿到两仓合计。出现 504、502 或 200 后读失败时，还要判断错误发生在哪一跳。

**建议怎么使用？** 已有 Go 代理时，在固定的只读路由使用 [QuoteProxy](../../labs/go-errgroup-warehouse-cancel/quote_proxy.go)，共享连接池，每次转发从入站请求单独派生时限。由[结算入口](../../labs/go-errgroup-warehouse-cancel/checkout.go)为本次询价创建独立预算，[两仓并查](../../labs/go-errgroup-warehouse-cancel/quotes.go)在一仓缺价时取消另一仓。没有代理看[直连隔离](#http2-isolation)。已有 NGINX 时看[HTTP/1.1 断开处理](#proxy-abort)，需按实际协议复验。

- 代理或其外层处理器先到期，结算入站取消。结算自己先超时，代理收到上游的 504 响应头。502 也要区分上游拒绝缺价和代理没有拿到响应。结合代理事件、结算入站状态和调用方正文结果判断。
- 若代理已转发 200 后才超时，即便正文中的金额能解析，也应在读失败时拒收。只用当前地址版本的完整结果。新询价可能再次计费。已创建运单时另看[原单核对](carrier-create-unknown.md)。
- 从仓库根运行 `go -C labs/go-errgroup-warehouse-cancel test -count=1 -v -run '^TestHTTP2QuoteProxy' .`。见[配置、命令与七组结果](../../labs/go-errgroup-warehouse-cancel/README.md#http2-proxy)、[三跳断言](../../labs/go-errgroup-warehouse-cancel/http2_proxy_test.go)及[连接计数](../../labs/go-errgroup-warehouse-cancel/http2_test.go)。
- 2026-12-23，macOS arm64、Go 1.26.11、x/sync v0.25.0，真实 TLS 回环。六组并发对照均为每跳一条连接，另一笔得到 10100 分，重查 5300 分。另验 200 后断流拒收。未验证浏览器、NGINX HTTP/2、多级代理或真实计费。

<a id="proxy-abort"></a>

## 顾客取消运费询价后，NGINX 后面的两仓为什么还在查？

如果旧报价没有继续计算的价值，在只读询价路径保留 `proxy_ignore_client_abort off`，把结算请求的 context 传给两仓。即使启用了断开传播，也要设总预算。代理忽略断开时，客户端已经看到 `AbortError`，结算服务仍可能等满预算。需要可靠执行的业务要单独设计任务持久化和恢复。

[Node.js 调用方](../../labs/go-errgroup-warehouse-cancel/testdata/buyer.mjs)经[单层 NGINX](../../labs/go-errgroup-warehouse-cancel/testdata/quote.conf)请求 [Go 结算服务](../../labs/go-errgroup-warehouse-cancel/checkout.go)。[联调测试](../../labs/go-errgroup-warehouse-cancel/proxy_test.go)中，off 时主动取消传到两仓，on 时等到 2 秒预算用尽。另两组让顾客保持连接，代理读超时与结算预算先到时都记录 `504 504`。前者结算入站已取消，后者由结算主动写出 504。应联合查看调用方结果、入站取消和结算写出的状态。

2026-12-20，macOS 26.5 arm64、Node.js 22.16.0、NGINX 1.28.0、Go 1.26.11、x/sync v0.25.0。四组经代理重新询价均得到 10100 分。[配置、命令与四组证据](../../labs/go-errgroup-warehouse-cancel/README.md#proxy-abort)只覆盖真实回环 HTTP/1.1，未测浏览器关页、HTTP/2、跨机器或收费。

<a id="first-valid-quote"></a>

## 第一家先返回 503，能否继续等备用报价？

结算要的是当前购物车的首个可用报价，不是首个完成的 Future。A 的 503 令 `anyOf` 失败，C 的错购物车 HTTP 200 也不能使用；JDK 聚合在同一截止时间内接住 B 的 1749 分。全失败及统一到期分别处理，晚包不改写已超时的结果，合法 0 分仍可新报价。适合任一可用报价即可的流程；不能用于比价或重发写操作，也不自动取消底层请求。

2026-12-19，Debian 13 x86_64、OpenJDK 21.0.13.1，历史回环 HTTP 实测。[接入与命令](../../labs/jdk-first-valid-carrier-quote/README.md) · [真实回环对照](../../labs/jdk-first-valid-carrier-quote/Verify.java)

<a id="retired-quote-callback"></a>

## 第一次询价已结束等待，为什么迟来的回包会触发第三次询价？

合并的是同授权、同报价输入的只读请求。上游到期退役第 1 次后，第 2 次已登记。旧回包按业务键直接删除，会让第三个等待者误以为没有在途查询。用 `ConcurrentHashMap.putIfAbsent` 登记，用 `remove(key, owner)` 只退役或完成自己的 Future；等待者的一次局部超时只改自己的副本。

[实测、接入与命令](../../labs/jdk-quote-flight-ownership/README.md) · [Java 断言](../../labs/jdk-quote-flight-ownership/Verify.java)。合成报价下对照发起分支 3 次与 2 次，修订 2 保持 1200 分。未发出实际 HTTP；单请求取消和传输预算仍需看[代理联调](#proxy-abort)。

<a id="quote-timeout-callback"></a>

## 一笔运费超时后写审计，其他结算也收不到超时怎么办？

**把慢审计移出 Future 的同步完成回调。** 结果只代表本次报价，接口回复不等慢审计；用显式的专用执行器处理审计阶段，定义队满和失败处理。即使查询没有合并，超时的执行线程仍可能共享。已有共享查询则同时保留各调用方自己的等待副本；传输和执行器另有独立预算。

[接入、运行和边界](../../labs/jdk-quote-timeout-callback/README.md) · [真实 JDK 计时及对照断言](../../labs/jdk-quote-timeout-callback/Verify.java)。OpenJDK 21.0.13.1 实测，同步审计卡住后另一笔 25 ms 定时在观察 350 ms 后仍未完成；隔离后审计未释放，另一笔已报超时。无 HTTP 或审计服务联调。

<a id="retry-origin-clock"></a>

## Retry-After 写的是日期，本机快了 90 秒怎么办？

有明确的补查许可，且确认两份日期来自同一个未被代理改写的可信源时，用原响应的 `Retry-After` 减去 `Date`，收到后按这个间隔等，不能用偏快的本机时钟把等待砍成零。日期不可信或剩余预算不足，就不再发。整秒格式不需要用 Date 换算。

[接入与命令](../../labs/jdk-http-retry-after-budget/README.md#origin-clock) · [真实 HTTP 实验](../../labs/jdk-http-retry-after-budget/VerifyClockSkew.java)。Java 21 回环验证按同源日期等待后得到 1850 分；预算只有 500 毫秒时只发一次。未调真实承运商或扣减额度。
