# 下单结算抢最后一件库存

**解决什么业务问题？** 两个顾客都在购物车里看到最后一件，到了结算不能都成功。多行结算时如果一件不足，不能扣掉其它商品却没有订单。

**建议怎么使用？** 订单与库存同在 MySQL 时，优先用 InnoDB 的**同库事务 + 条件扣库存**。按 SKU 固定顺序扣减，并在同一事务保存订单和预留。SQL 只在仍可售且库存不少于需求量时更新。付款前重复提交同一个请求，按买家、请求键和同一份业务内容返回已有订单。

| 方案 | 适用条件与取舍 | 证据 |
| --- | --- | --- |
| MySQL 8.0 / InnoDB 条件更新 + 唯一请求键 | 现有关系库可承担原子库存及订单；热点行会串行，需监控等待和事务耗时 | [Java/JDBC 可运行示例](../../labs/mysql-checkout-reservation/README.md)：库存竞争、同键重试、改数量冲突和回滚 |
| 同 SKU 多条有不同成交价的订单行 | [先按库存键合计再条件扣减](#grouped-checkout-stock) | 真实 MySQL 反例漏扣；按原明细履约，缺一项整单回滚 |
| 先读数据库行并显式加锁，再执行复杂业务规则 | 当必须在锁内读取多个当前值并依据其组合决策时考虑；锁持有时间更长，需统一加锁顺序 | 候选，未在本场景单独实测 |
| [同步预留响应丢失或重试超时](#http-reservation) | 调库存接口保留单件或同一 SKU 多件，按号重放成功结果。保护行会串行化请求 | JDK HTTP + H2 文件库实测，未联调订单库 |
| [异步预留消息的接管](#worker-recovery) | 已有入队请求，库存端只裁决一条单 SKU 申请，可接受异步返回结果 | Valkey Streams + SQLite 单机联调，覆盖实际进程强停、重投、冲突和余量竞争 |
| [先受理再发消息，按申请补扫](#trim-reconciliation) | 担心消息没发出或流被裁剪，库存端可持久保存每笔申请 | Valkey Streams ＋ SQLite 单机实测，覆盖受理后强停、裁剪、迟到重投和补扫竞争 |
| Redis 预占再异步落库 | 适合有非常热 SKU 且能承担库存状态同步与补偿的架构；缓存扣减成功不等于订单已落库 | 本场景未联调，不作为已验证的接入方案 |

[锁超时和死锁重试](../../labs/mysql-checkout-reservation/README.md#lock-retry)补验真实 1205/1213、先完整回滚再用原键开启新事务、重试次数用尽不留半张订单。不把提交结果不明当作普通锁错误。

[提交断线按原键确认](../../labs/mysql-checkout-reservation/README.md#commit-gap)在真实 JDBC/TLS 链路截断提交请求或成功响应。两条分支客户端都收到 08S01：主库查到原单就核对内容，没查到也只用原键同内容跑正常事务，不换键。最终各一单、两条预留，库存从 5/7 变 3/6 一次。2026-12-09 MySQL 8.0.46 与 Connector/J 8.4.0 实测；不含支付、连接池和部署故障切换。

服务端报价和勾选行 → 短事务插单、逐 SKU 条件扣减与写预留 → 提交后输出订单号。失败完整回滚。已读库存量可能过期，已知回滚不会视为订单已受理；网络中断导致提交结果不明时用原请求键确认。

2026-12-08 在真实 MySQL 8.0.46 + Connector/J 8.4.0 实测，未联调支付、跨库或真实商城。[同库生命周期实验](../../labs/mysql-checkout-reservation/README.md#下单和到期还库存用同一套表)继续用实际结算订单关单：只还本单预留，关单后同键提交也不重开。调度选型见[关单场景](order-unpaid-timeout.md)；购物车优惠券报价见[限品券门槛](coupon-scoped-threshold.md)。

## 每人每天限购，跨天取消不动当天额度

**解决什么？** 库存还有货，但同一个用户不能用两个不同请求在同一天买超过上限；凌晨取消昨天的待付款单，也不能把今天的购买名额释放出来。

**怎么用？** MySQL 同库时，按「买家＋限购对象＋业务日」给额度单独建唯一行。服务端确定业务时区和入单时点，订单保存开始时使用的日期；提交订单、占额度和扣库存同事务。取消只允许按待付款状态成功一次，用原单保存的桶键还额度。重试键只关联原请求，不代替按买家限量。

- 本例是每买家、每 SKU、北京时间每天 1 件，待付款时开始占名额，待付款取消允许回补。需要限 SPU、活动或全店时，应换成实际规则的限购键；如果按支付成功计数，或者取消也不返额度，不要照搬本例的占用/释放条件。
- 单库建议用条件更新；独立 Redis 计数可做展示或流量预筛，但不能代替 MySQL 最终裁决。要用 Redis 作权威时，需另验证跨库一致、回补与漂移，当前无该组合证据。
- 超时重试时沿用原请求键，原单存在就查原单；适用失败的状态转换必须回滚。多个 SKU、多个限购口径或变更规则时要定义一致加锁顺序和版本，本例没有覆盖。

[最小依赖、运行方式与真库结果](../../labs/mysql-daily-purchase-limit/README.md) · [表结构](../../labs/mysql-daily-purchase-limit/schema.sql) · [事务代码与断言](../../labs/mysql-daily-purchase-limit/verify_limit.py)。

<a id="spu-daily-limit"></a>
## 同款不同规格共享每日限购

若政策是「买家对一个 SPU 当天最多两件」，红 1＋蓝 2 在同一购物车就应拒绝，两个独立请求也必须争同一行。**按 SPU 合计占每日额度，按 SKU 扣库存**：按请求键插单，固定顺序占 SPU 桶、扣 SKU 库存，任一失败全部回滚。仅限制本单与累计每日是两种业务规则；前者只需在本单按 SPU 合计，后者才需要持久化额度。

[接入、运行与核对](../../labs/mysql-spu-daily-limit/README.md) · [启动脚本](../../labs/mysql-spu-daily-limit/verify.sh) · [表结构](../../labs/mysql-spu-daily-limit/schema.sql) · [事务及实测断言](../../labs/mysql-spu-daily-limit/verify_spu.py)。MySQL 8.0.46 实测同车拒绝、不同规格真实争锁、后续缺货整单回滚及次日原键重放。该轮没验证真实活动、规则改版、取消和支付；取消边界见下节。

<a id="spu-cancel-original-hold"></a>

### 昨天的同款限购单今天取消，只返昨天的占用

**解决什么？** 红、蓝色共用一个限购桶；昨日订单今天取消，不能把今日额度放宽，SKU 换归属也不能改写原单用量。

**怎么用？** MySQL 同库采用原订单业务日和 SPU 占用快照，取消和支付抢同一订单行；取消赢才按原 SPU 返额、按原 SKU 回库存。若业务不允许取消返额，不能照搬；按 SKU 而非同款计数时，键与明细改用 SKU。

[接入和运行](../../labs/mysql-spu-daily-limit/README.md#cancel-original-hold) · [取消及两连接验收](../../labs/mysql-spu-daily-limit/verify_cancel.py) · [原占用快照 DDL](../../labs/mysql-spu-daily-limit/schema.sql)。MySQL 8.0.46 实测跨日取消、换归属后的原桶归还、两种付款与取消争锁、重复和账异常回滚。只验本库状态，不是支付渠道实测。

## 购物车改数量，旧结算报价不要悄悄变更

**解决什么？** 客人打开结算时确认 1 件 ¥10，其他端后来把购物车改成 3 件。若结算协议要求对应当前购物车，旧报价不能无声变成 3 件 ¥30。

**怎么用？** 报价绑定购物车版本。修改和下单事务锁同一根行；未受理旧报价返回重新确认，已经创建订单的同键重试优先回原单。保留服务端报价的数量和金额，不能按重试时的新购物车重新算。若产品支持的是“独立快照下单”，不能一概按购物车版本拒绝；独立有效期及重新校验尚未在这里验证。

[真实 MySQL 8.0.46 双向等待实验](../../labs/mysql-cart-quote-revision/README.md) · [事务代码](../../labs/mysql-cart-quote-revision/verify_quote.py)。执行 `sh labs/mysql-cart-quote-revision/verify.sh`：改量先完成时旧报价不落单、不扣库存；提交先完成则以后续同键仍拿到原金额。只验合成单 SKU，不含生产购物车、调价、支付或界面。

## 限送商品预览通过，提交时规则或地址已变

**解决什么？** 勾选的普通商品与限送商品一起结算，预览曾经通过，提交前后台变更了可配送省份或买家改了所选地址。

**怎么用？** 预览只提示。新请求在扣库存和占券前按服务端所选地址、受限行和当前规则重验，同库可以使用 InnoDB 锁定读。受限行不配送时拒绝整单并标出受影响商品；原单已经受理就按同键同内容返回原回执，不再用新规则拒绝原单。

[MySQL 8.0.46 运行命令与可核对结果](../../labs/mysql-checkout-region-rule/README.md) · [完整事务和竞争断言](../../labs/mysql-checkout-region-rule/check.py)。实测规则、地址或提交先行时的等待与结果，未接真实配送接口；库存预留、券和事件表是同事务占位记录。[发货地址快照](shipment-address-snapshot.md)则解决已下单后的履约地址归属。

如果购物车在下单前**已经真实冻结库存**，不要重复扣减。见[原冻结归属移交](cart-hold-quantity.md#order-handoff)，同库可按[整单](cart-hold-quantity.md#multi-order-handoff)交接。订单和库存分库时见[单份预留的裁决](cart-hold-quantity.md#cross-db-verdict)，[查单结果有歧义](cart-hold-quantity.md#ambiguous-verdict)就保留冻结，按原号复查。

<a id="worker-recovery"></a>

## 库存已经扣了，预留消息还没确认，接手会再扣一次吗？

**先确定扣的是哪份库存。** 如果要求下单时同时建单并预留，优先用上面的 MySQL 同库事务。若下单服务已经把单 SKU 预留请求交给异步队列，库存端需要在消费失败时按原预留号恢复。这里验证 Valkey Streams 消费者组和 SQLite 单库的处理方式。它不涵盖生产者投递保证、Redis 先扣后写库、跨库下单或订单超时释放。

1. 消费者拿到新条目或接管超时条目，都执行[同一库存事务](../../labs/valkey-stream-stock-reclaim/reservation.py)。把稳定的预留号绑定 SKU 和数量。首次请求按余量条件更新，并在同一事务保存成功或缺货回执。重发换消息 ID 也查原结果。
2. 同号改数量或 SKU，先持久化冲突再确认，保留原回执交给人工核对。真正修改已冻结数量查[购物车改量](cart-hold-quantity.md)。本例缺货是终态，补货不会让旧拒绝自动变成预留。
3. 接管时旧消费者可能仍在写库。锁忙、提交不明或冲突记录写失败时不确认。接管者用原号重读。提交成功后用[确认脚本](../../labs/redis-stream-owner-ack-guard/ack.lua)在 Valkey 内同时核对消费者和投递次数，迟到的旧确认不能移掉新持有者的待办。该脚本只管消息确认，库存去重仍依赖业务库。

在仓库根运行 `sh labs/valkey-stream-stock-reclaim/verify.sh`。见[依赖、步骤与输出](../../labs/valkey-stream-stock-reclaim/README.md#worker-recovery)、[运行脚本](../../labs/valkey-stream-stock-reclaim/verify.sh)、[接管对照](../../labs/valkey-stream-stock-reclaim/verify.py)及[强停、抢最后一件与回执核对](../../labs/valkey-stream-stock-reclaim/verify_recovery.py)。

2026-12-18，macOS arm64、Valkey 8.1.12、SQLite 3.50.4。提交前强停后库存 7 → 7 → 5，提交后确认前强停为 7 → 5 → 5，两种情况各一份回执。并发抢一件只有一个成功。这组接管要求流中仍有正文。裁剪时见[按受理申请补扫](#trim-reconciliation)。未验证生产流量、集群切换或真实订单接入。只关心页面收到旧库存时查[展示快照](stock-display-out-of-order.md)。

<a id="held-skus"></a>

## 第一笔预留回执串货，怎样让其他商品继续补扫？

**先找出受影响的货号，再分页。** 若红款申请的回执写成蓝款，两个余额都值得怀疑。暂停这两款的裁决与消息确认，让没有发出消息的绿款继续走[按申请补扫](#trim-reconciliation)。这要求库存按 SKU 独立核算。共享库存池或整单预留不能拆开处理。

库存服务用 [held_skus](../../labs/valkey-stream-stock-reclaim/intents.py) 查待核货号，另用 `unresolved` 查申请。回执没有原单时，后者可能为空。核对原单与实际库存流水，获批修正后按原号重试，消费与补扫共用同一份回执。没有独立证据时保持暂停。

[运行和核对命令](../../labs/valkey-stream-stock-reclaim/README.md#held-skus) · [联调断言](../../labs/valkey-stream-stock-reclaim/verify_trim.py)。2026-12-25 本机 Valkey 8.1.12 与 SQLite 3.50.4，页长 1 时绿款先扣一次，红款消息仍待确认，修复后重放未二扣。未验生产调度或自动修复。

<a id="trim-reconciliation"></a>

## 预留流被裁剪，待处理为零，怎样确认没有漏扣库存？

**解决什么业务问题？** 两条预留已经领走，一条尚未领走。流被裁剪后，接管能报告两条已删除的 ID，却看不到未领的那条。已领的两条里也可能一条扣过、一条还没扣。不能照着删除数量补扣。

**建议怎么使用？** 允许异步确认、库存服务能先持久受理单 SKU 申请时，把申请和回执放在库存库里，Valkey Streams 只传预留号。消息及时触发，按申请查缺回执可以补漏。若流中仍有完整请求，只处理消费者中断，选[原消息接管](#worker-recovery)。必须同时建单和扣库存时，优先用上面的 MySQL 同库事务。没有受理记录和可信原单时，仅凭删除 ID 无法恢复内容。

1. 库存入口鉴权后调用 [accept](../../labs/valkey-stream-stock-reclaim/intents.py)。预留号、SKU、数量一起提交，再调用 `wake`。同号换数量或 SKU 拒绝。受理成功只表示可追查，要等回执才能确认预留。
2. 消费者调用 `consume`，补扫调用 `sweep`。两条路径都按原号读取申请，复用[同一扣减与回执事务](../../labs/valkey-stream-stock-reclaim/reservation.py)。成功或缺货只记一次。消费者在提交后核对持有者再[确认消息](../../labs/redis-stream-owner-ack-guard/ack.lua)，补扫不动他人待办。
3. 锁忙、提交结果未知时按原号查回执，退避重试。发送失败也要查未结申请。坏消息及缺少可信原单的请求暂停核查。需额外承担受理写入、定期扫描和证据留存。

用 Python 3.11+、SQLite、POSIX 工具及 Valkey 8.1.12，从仓库根运行 `sh labs/valkey-stream-stock-reclaim/verify.sh`。见[构建和运行入口](../../labs/valkey-stream-stock-reclaim/verify.sh)、[接入、SQL 与输出](../../labs/valkey-stream-stock-reclaim/README.md#trim-reconciliation)、[裁剪与并发断言](../../labs/valkey-stream-stock-reclaim/verify_trim.py)。

2026-12-18，macOS arm64、CPython 3.13.7、SQLite 3.50.4、Valkey 8.1.12。另有一笔受理后、发送前强停，因此待处理归零时仍查出三笔未结。补扫第二笔写回执失败，第一笔保留，第二笔回滚。修复后补齐两笔再重投，四个 SKU 各从 7 减到 5，各一份回执。仅验证库存端单机受理以后的流程，未验证订单侧可靠交付、跨库事务、持续调度或库存库丢失。

<a id="quote-deadline-locks"></a>

## 点击下单时还没过期，等库存锁时过期了怎么办？

**解决什么问题？** 等锁期间报价过期，旧请求不该扣库存；已经受理的同键请求不能因为报价过期而查不到原单。

**建议怎么使用？** MySQL 同库下单先锁购物车并查原订单。新订单锁到 SKU 后再独立读取数据库 UTC 时间，核对报价截止，过期则回滚。不把请求到达时间、事务开始时间或带锁语句的开始时间当作拿到锁的时间。此口径叫“受理校验时仍有效”，不等于承诺截止前提交。

[表结构](../../labs/mysql-cart-quote-revision/schema.sql) · [接入和运行](../../labs/mysql-cart-quote-revision/README.md#quote-deadline-locks) · [真实 MySQL 行锁断言](../../labs/mysql-cart-quote-revision/verify_quote.py)。先等购物车锁或库存锁、再越过截止，均不扣库存、不落单；旧同键还可回原单。单 SKU，不覆盖支付或真实网络断线。

<a id="http-reservation"></a>
## 库存预留 POST 超时，重试两次都成功会扣两次吗？

**建议怎么使用？** 库存是独立 HTTP 接口且只预留单 SKU 时，客户端在首次发送前保存预留号。库存端在一次事务中扣减并写成功回执。原请求和重试都返回 201 时按同号合并结果。不要用剩余件数或 ETag 推断哪笔成功。

- 订单调用方按原号、原 SKU 和原数量重试。库存端先查回执，内容相同返回原结果，改件数则 409。新请求才校验 `If-Match`。异号争最后一件，旧版本返回 412，重新读到余量 0 后再提交是缺货 409。
- 重试得到 503 且一时查不到回执时，原请求仍可能在等锁。退避后用原号核对，超限转人工核查。不能换号重扣或直接归还。需要当前库存时重新 GET，历史回执没有当前 ETag。
- 若必须原子建单并扣多件，优先用上面的 MySQL 同库事务。允许异步、要在缺货时也持久记录拒绝，考虑[消息接管](#worker-recovery)。已有购物车冻结要移交订单，见[冻结移交](cart-hold-quantity.md#order-handoff)。

从仓库根用 JDK 21 运行 `sh labs/jdk-http-h2-reservation-replay/verify.sh`。见[依赖、运行与读回 SQL](../../labs/jdk-http-h2-reservation-replay/README.md#http-reservation)、[脚本](../../labs/jdk-http-h2-reservation-replay/verify.sh)和 [HTTP 与 JDBC 代码](../../labs/jdk-http-h2-reservation-replay/Verify.java)。2026-12-19，macOS arm64、OpenJDK 21.0.5、H2 2.3.232 回环实测。两个同号请求同时等锁，最终只扣一次。另一组 A 的回执为 5 件、版本 18，B 扣后当前为 3 件、版本 19，重放 A 仍回原结果。仅验证单租户成功回执保留期间的同步预留，未验进程强停、跨库补偿、回执过期或真实商城。

<a id="spring-lock-return"></a>

## Spring 结算捕获锁超时、正常返回“请重试”，为何券还是已用？

1205 默认只回滚等待的库存语句。如果 `TransactionTemplate` 的回调捕获异常后正常返回，可能提交之前写的草稿和券。首选让异常穿出事务，在外层映射结果；必须在回调内返回时，先标记 `setRollbackOnly()`，等最外层结束才响应。之后按原请求键与原清单重试，不换键，也不要把提交断线映射成已回滚。

[最小依赖、代码和核账](../../labs/spring-mysql-checkout-lock-return/README.md)实测 Spring 6.2.19＋MySQL 8.0.46：正常返回时已用券、库存仍为 5、有草稿；两种修法都恢复未用券、库存 5、无草稿，释放锁后原键成功且重放仍只有一份预留。未联调代理、连接池或支付。

[Java 联调源码](../../labs/spring-mysql-checkout-lock-return/Verify.java) · [运行脚本](../../labs/spring-mysql-checkout-lock-return/verify.sh)。

<a id="grouped-checkout-stock"></a>

## 同 SKU 两条订单行，为什么 UPDATE JOIN 只扣了一条？

MySQL 的多表 UPDATE 对每个匹配目标行只写一次。两条 A 分别 2 件、1 件时，不能把原始订单行直接 JOIN 库存后就期待扣 3。先锁已确认订单，对库存键 `SUM(qty)` 并固定顺序做条件更新，最后同一事务登记成功；只在扣减侧合计，履约明细和原价不能合。真实 MySQL 中 A=2/B=2，重试不再扣，库存不足或缺 SKU 则全单回滚。

[接入与运行](../../labs/mysql-grouped-checkout-lines/README.md) · [运行脚本](../../labs/mysql-grouped-checkout-lines/verify.sh) · [真实 MySQL 核账](../../labs/mysql-grouped-checkout-lines/check.py)

<a id="order-receipt-session-id"></a>

## 下单重试没插入新行，为什么返回别人上一次的订单号？

复用 MySQL 连接时，`INSERT IGNORE` 插入 0 行不代表 `LAST_INSERT_ID()` 清空。按登录会员和原请求键查已保存订单并核对原内容；不要用连接状态作回执。存在更多唯一键或更新触发器时，不要照搬空更新。扣库存和外发仍需要各自的事务保证。

[接入说明](../../labs/mysql-order-receipt-session-id/README.md) · [唯一键 DDL](../../labs/mysql-order-receipt-session-id/schema.sql) · [两条实际 MySQL 连接验证](../../labs/mysql-order-receipt-session-id/check.py) · [运行脚本](../../labs/mysql-order-receipt-session-id/verify.sh)。实测反例返回 A，按键后返回 B，换金额拒绝、跨会员独立；没有测 Hikari、扣库存或支付。

<a id="sku-reprice-replay"></a>

## 商品改价后第一次下单要重报价，已下单但丢回包怎么办？

先按认证会员和原请求号读取已提交回执。相同内容回原订单与原价，改量或改报价拒绝；没有回执才[复核当前同版价格](catalog-sku-price-publication.md#checkout-price-read-view)及库存。标价为 ¥12 的旧请求先拒绝；顾客确认 ¥15 后可下单。涨到 ¥17 时，已受理请求回原单 ¥15，库存不再扣。新顾客带相同客户端键不会拿到他人的订单。

[接入与命令](../../labs/mysql-checkout-price-replay/README.md) · [Java 与真实 JDBC 断言](../../labs/mysql-checkout-price-replay/Verify.java) · [表结构](../../labs/mysql-checkout-price-replay/schema.sql) · [启动脚本](../../labs/mysql-checkout-price-replay/verify.sh) · [隔离数据库](../../labs/mysql-checkout-price-replay/check.py)。2026-12-21，实测单 SKU、独立重连查原单和库存前后状态；不含真实断网、并发或支付。

<a id="redis-quota-exec-errors"></a>

## Redis 临时限额写回执报错，为什么余量还是变了？

EXEC 的执行期错误不会撤销成功的其他命令。仅限独立的单 SKU 临时配额时，可将余量和本次请求放一起，先校验旧回执、数量和余额，最后执行一次 HSET。真实订单扣库存应复用同库可回滚的方案；Redis 临时回执不能替代订单回执。

[接入与命令](../../labs/redis-stock-receipt-exec/README.md) · [预检及单次写](../../labs/redis-stock-receipt-exec/reserve.lua) · [真实 Redis 回环断言](../../labs/redis-stock-receipt-exec/test_exec.py)。EXEC 部分成功导致余量 3 没回执；修正版正常提交并保留回执，重试不重复扣。未验持久性、故障切换或集群。

<a id="redis-quota-cancel-round"></a>

## 临时限额取消后旧请求又来了，怎样避免多退和重新扣量？

**推荐：只做临时单 SKU 配额时，用 Redis 同一 Hash 记余量、轮次、原预留与取消终态。** 接在活动配额入口，应用校验请求归属，Lua 按原占用数归还并一次 HSET 改余量和状态；到新轮次必须验代号，不因请求号碰巧相同就归还。已取消的原号不重新占用。未知原号不是取消成功；正式订单仍用可回滚的 MySQL 库存事务。

2026-12-22 真实 Redis 7.4.12 实测，两客户端取消只将 3 恢复到 5 一次，随后另单占用留下 1，旧重放不动。新轮同号后的余量 3 不被旧取消改变；仅当前轮号能归还。[接入和隔离运行命令](../../labs/redis-stock-receipt-exec/README.md#cancel-round) · [领取与取消 Lua](../../labs/redis-stock-receipt-exec/quota-lifecycle.lua) · [双连接实测](../../labs/redis-stock-receipt-exec/test_quota_lifecycle.py)。未验实际库存、TTL、切主或多 SKU。
