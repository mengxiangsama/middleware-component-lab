# 商品页查不到库存时，怎样保护下游并避免误报售罄？

**解决什么业务问题？** 买家查了两个已经删除的商品，随后连有货的商品也读不到库存。另一种情况是一个慢请求占满调用端的并发名额，后来的请求都被本地拒绝。两者都可能让共享熔断器误判库存服务故障。

**建议怎么使用？** 先问清库存接口怎样标识商品不存在、页面能等多久、是否有满足新鲜度要求的备用读源。Java 服务直连单个读源、需要隔离慢请求和持续故障时，推荐在库存客户端复用一套并发控制和熔断状态。只有合法数量 0 才展示零库存。缺少 SKU 要单独处理，暂时不可查就提示稍后重试。

| 选型条件 | 接入点及取舍 |
| --- | --- |
| 库存域名更新后客户端仍取旧地址 | [Node.js 按最短 TTL 刷新](#dns-refresh)，合并同名解析。已建立的长连接另看[按地址换池](#dns-pool)。 |
| 商品详情批量访问，慢请求挤占名额或持续 503 | [应用内隔离](#read-isolation)能区分本地繁忙和远端故障。每个进程各自统计，同一读源的 SKU 共用故障窗口。 |
| 已用 Core NATS，库存应答缺字段或旧回复晚到 | [库存请求应答](#stock-reply)验证协议和迟到隔离，不处理读源过期。 |
| 主要问题是 429 或 503 明确要求等待，且只需一次重试 | [JDK 等待预算](#read-budget)无需额外库。需要调用方执行等待、核算剩余时间，单独使用没有并发隔离和熔断。 |
| 已有 NGINX 和可信备用实例，需要在主读 503 时继续查询 | [主备有界切换](#read-backup)在代理层生效。增加备用负载，代理本身无法证明库存够新。 |
| Java 客户端和 NGINX 都会重试，或主站慢到切备时已超时 | [统一控制重发](#proxy-budget)，应用只尝试一次，代理负责切备。要单独监控主站，避免备用长期掩盖故障。 |

<a id="stock-reply"></a>
## 库存服务返回空数量或晚到的零，页面应该怎么办？

已有 Core NATS 时，页面用带截止时间的请求查库存，服务端按请求自带地址应答。只接受对应货号的明确非负整数。缺货号单独展示，数量缺失、矛盾、超时或无订阅者均不报售罄。重查只能在剩余预算内发新请求。若现有库存服务直接提供 HTTP 接口，优先用[应用内隔离](#read-isolation)，无需为此增加 Broker。

[应答契约和运行命令](../../labs/nats-core-request-reply/README.md#stock-reply) · [库存客户端](../../labs/nats-core-request-reply/stock.go) · [真实应答测试](../../labs/nats-core-request-reply/stock_test.go) · [队列组](../../labs/nats-core-request-reply/main.go)。进入实验目录后用本机独立服务运行 `STOCK_TEST_URL=nats://127.0.0.1:14222 go test -mod=readonly -count=1 -v .`。2026-12-24，NATS Server 2.15.3、nats.go 1.47.0，11 种异常应答未提供数量，第一次超时后迟到的零没有覆盖第二次的 7。未联调真实库存数据库或前端。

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

先检查[等待建议是否唯一](#ambiguous-retry)。页面直接保留暂不可查，不能缩短等待后提前重发。接入 [JDK 决策代码](../../labs/jdk-http-retry-after-budget/Verify.java)，先为下一次请求留出 2 秒，再判断建议时间。应用内隔离示例遇到带 `Retry-After` 的 503 直接停止重试，未接入此等待算法。

运行 `java --add-modules jdk.httpserver labs/jdk-http-retry-after-budget/Verify.java`。2026-12-22 在同一 Mac 用 JDK 21.0.5 复跑[等待预算实验](../../labs/jdk-http-retry-after-budget/README.md)。秒数与绝对日期分别计划等待 2 秒和 3 秒，两次命中后均为 200。超预算、非法头和 POST 均只命中一次。只记录计划等待，未按该时长睡眠。

<a id="read-backup"></a>
## 已有主备读源，怎样限制切换次数？

仅给只读路径设置 `proxy_next_upstream http_503` 等允许切换的条件及 `proxy_next_upstream_tries 2`，后者包含首访。按[依赖及配置](../../labs/nginx-stock-read-fallback/README.md)在 Linux 运行 [sh labs/nginx-stock-read-fallback/verify.sh](../../labs/nginx-stock-read-fallback/verify.sh)。2026-12-07 历史记录中 NGINX 1.30.8 回环主备返回 503、200 时读到 7，两边都 503 时保留错误且没有第三次访问。2026-12-22 在 Mac 用 NGINX 1.28.0 另跑同一 Python 验证，四组结果一致。未重跑 Linux 1.30.8 构建流程。

<a id="proxy-budget"></a>
## 库存只查一次，为什么主备各收到两次？

若 503 只代表单个读实例故障、备用满足库存时效，建议让代理保留一次切备机会，应用不再重发。在库存适配器创建并复用 [InventoryReader.viaFailoverProxy](../../labs/resilience4j-inventory/InventoryReader.java)，基础地址指向代理的 `/stock/`。在[只读代理配置](../../labs/nginx-stock-read-fallback/reader.conf.template)里设 `http_503`、总尝试次数 2 和切换时间窗口。保留本地并发保护和熔断，代价是主备都失败后本次查询直接结束。

- **按两端实收核对。** 默认直连策略遇到代理最终 503 会重发，同一次读取产生两条 `503, 503`，加起来四次源站访问。改用专用构造方法后，连续三笔都遇到故障，主备合计分别命中 2、2、0 次。前两笔暂不可查，第三笔已熔断。
- **单独看主站是否恢复。** 等待期后，两次探测各自都是主站 503、备用 200，应用熔断器就能关闭。备用按约定返回数量 0 时才可展示零库存。主站仍需排查。
- **慢响应和等待建议分开处理。** 主站约 700 ms 后才回 503。切换窗口 250 ms 时不切备，1300 ms 时切备得到 7。窗口只限制能否再试。若等待指示适用于所有实例，显式关闭代理切备，让调用方看到 `Retry-After`。否则代理可能先从备用拿到 200，调用端看不到等待头。

按[构建步骤和结果表](../../labs/nginx-stock-read-fallback/README.md#proxy-budget)指定独立的 `NGINX_BIN`，从仓库根运行 [sh labs/resilience4j-inventory/verify.sh --proxy](../../labs/resilience4j-inventory/verify.sh)。核对 [Java 读取与熔断](../../labs/resilience4j-inventory/ProxyReadDemo.java)和[代理日志与主备实收](../../labs/nginx-stock-read-fallback/verify_reader.py)。2026-12-22 在 macOS 26.5 arm64 上联调 NGINX 1.28.0、Resilience4j 2.3.0、JDK 17.0.16 和 21.0.5、Python 3.13.7。整套对照共 14 条代理访问，主站收 14 次，备用收 9 次。

<a id="body-budget"></a>
## 备用已经回 200，正文卡在一半，商品页要继续等吗？

**建议不要等到代理读超时，也不把半截数字当库存。** Java 调用端使用[完整正文截止](../../labs/resilience4j-inventory/InventoryReader.java)，在商品详情的库存适配器接入代理专用读取，把等待时限留给整笔只读查询。NGINX 负责主 503 时切到备用；Java 只发一次，超时回暂不可查。若没有可信备用，可跳过主备设计，在直连适配器照样限制完整正文等待；本实验只验证单层代理方案。

按[依赖、配置和结果](../../labs/nginx-stock-read-fallback/README.md#body-budget)运行 `sh labs/resilience4j-inventory/verify.sh --proxy`。2026-12-22 云端实测 NGINX 1.28.0、Resilience4j 2.3.0、JDK 21.0.13.1。备用分段返回完整 `72` 时成功；只发 `7` 后暂停时，450 ms 预算到期返回暂不可查，主备各只收到一次，源站处理器仍未退出。核对[Java 业务断言](../../labs/resilience4j-inventory/ProxyReadDemo.java)、[源站与代理证据](../../labs/nginx-stock-read-fallback/verify_reader.py)。未验证浏览器整页等待、生产源站取消或真实库存。

## 接入边界

- 只重发无副作用的库存读取，无写入需要补偿。展示结果不能保证下单成功。对预留、取消或扣减，另查[下单库存预留](checkout-stock-reservation.md)。若是下架后旧值又可见，查[库存事件与缓存版本](stock-display-out-of-order.md)。
- 应用重试和代理切换叠加会放大源站请求。先选一层负责重发，再核算总调用时间和实际访问次数。已联调 Java 读取与单层 NGINX。等待预算算法单独验证。多层代理的端到端上限、跨副本总并发上限和真实库存数据一致性仍待验证。
- [维护记录](../maintenance-log.md)可按日期和“库存”查证版本及范围。组件入口见[服务治理](../components/service-tools.md)和[流量路由](../components/traffic-routing.md)。

<a id="ambiguous-retry"></a>

## 库存查询收到两条 Retry-After，能按第一条零秒立即再查吗？

建议保留 429 或 503，页面显示暂不可查，不能当作库存为零。把检查放在只读库存客户端[决定是否重发](../../labs/jdk-http-retry-after-budget/Verify.java)之前。重复字段或合并成一行的多个秒数都停止本次自动重试，记录异常并核对代理与源站。若只有一个合法建议，再按[剩余预算](#read-budget)判断。若服务不允许自动重试，直接透传失败即可。

2026-12-26，OpenJDK 25 本机回环，先零秒再三十秒的 429 从两次请求降为一次。未验真实网关。[运行和结果](../../labs/jdk-http-retry-after-budget/README.md#ambiguous-retry) · [源站计数断言](../../labs/jdk-http-retry-after-budget/VerifyAmbiguous.java)

<a id="dns-refresh"></a>

## 库存服务滚动更新后，商品页还在查旧地址，缓存到期时又一起发 DNS 请求怎么办？

**先定位旧地址来自哪一层。** 若 Node.js 客户端自行解析 A 记录，在建立新连接前用[按主机共享的地址缓存](../../labs/node-dns-stock-ttl/verify.mjs)。按最短 TTL 淘汰整组地址，并发缺失只发起一次解析。若服务发现由代理统一管理，先查代理如何刷新。已复用的旧连接不会因地址过期自动断开。

临时解析失败时让这一批调用者看到不可查，不能显示零库存。清掉在途记录后，后续请求可在剩余预算内重试。域名不存在先核对服务注册。这个方案不决定库存数据是否新鲜，也不合并不同商品的库存请求。

[回环 DNS 测试](../../labs/node-dns-stock-ttl/verify.py) · [接入与证据](../../labs/node-dns-stock-ttl/README.md#dns-refresh)。2026-12-27，Node.js 22.16.0、dnslib 0.9.26。实测一秒有效期后八个调用共用一次刷新，另验临时失败后恢复。未接库存 HTTP 服务或生产连接池。

<a id="dns-pool"></a>

## 库存 DNS 已经换址，为什么商品页仍从旧实例读到零库存？

若只是多个 A 记录调换顺序，先查[地址集合与复用](#dns-membership)。

**先查请求是否复用了旧连接。** 解析结果已经换新时，继续缩短 TTL 无法让已连接的套接字换目标。单地址切换时，将新读取交给新地址专用的 HTTP Agent。旧池停止接单，等已发请求完成后再关闭。页面接收响应前检查请求所属池，丢弃退休池的迟到结果。低频查询也可禁用复用，代价是每次建连。

[DNS 刷新](../../labs/node-dns-stock-ttl/verify.mjs) · [连接池和展示值检查](../../labs/node-dns-stock-ttl/verify_pool.mjs) · [启动入口](../../labs/node-dns-stock-ttl/verify.py) · [命令与结果](../../labs/node-dns-stock-ttl/README.md#dns-pool)。2026-12-27，Node.js 22.16.0、dnslib 0.9.26。实际回环 HTTP 与 UDP 联调，旧池回零后展示仍为七件。测试用地址映射到两个本机端口，未验证生产路由或库存数据一致性。

<a id="dns-membership"></a>
## 库存服务多地址轮换，怎么避免每次换序都重连？

单个商品串行查询、各副本等价且无需按 DNS 顺序分流时，先[刷新地址集合](../../labs/node-dns-stock-ttl/verify.mjs)，再[判断当前地址是否仍在集合中](../../labs/node-dns-stock-ttl/verify_pool.mjs)。只换序继续复用，被摘除才切池。它不能保证读到最新值，也不适用于必须跟随优先级的来源。

[命令和实测](../../labs/node-dns-stock-ttl/README.md#membership) · [回环服务](../../labs/node-dns-stock-ttl/verify.py)。2026-12-29，Node.js 22.16.0 与 dnslib 0.9.26，四次 UDP 查询后 HTTP 依次命中 40、40、41、41。未验证多地址并发排空与 TLS。
