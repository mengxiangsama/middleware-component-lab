# 支付回调重复或变更时，如何保证不重复触发履约

## 解决什么业务问题？

支付成功后回调可能重投，金额字符串也可能换一种精度写法。系统要判定重复、冲突和新的支付事件，不能让同一订单多次履约；尤其不能把不同金额、不同订单或不同币种当作简单重复成功。

## 建议怎么使用？

有单一权威订单库时，推荐**先精确归一化金额，再在同一事务里核对通知、可用的交易号和订单状态**。通知 ID 用于判定推送重投，渠道交易号用于判定是不是同一笔收款，订单状态用于限定是否能触发第一次履约。已付订单收到同交易的新通知不等于多扣一笔；拿到另一笔合格交易则记录待对账，不自动发货或退款。关闭订单另按下方专门路径处理。

| 方案 | 适用条件与取舍 | 已验证范围 |
| --- | --- | --- |
| JDK BigDecimal 精确分币 | 用于已验签的文本金额输入，不接受自动四舍五入；不替代持久化幂等 | [JDK 金额与回调](../../labs/jdk-decimal-callback-replay/README.md)：本机内存，19.9 和 19.9000 归一相同，19.901 不接受 |
| MySQL 通知键 + 交易键 + 同库 Outbox | 已有 MySQL；要区分同交易换通知 ID 与同一订单的另一笔成功交易 | [真实 MySQL 8.0.46 实测](../../labs/mysql-payment-notify-idempotency/README.md)：实际并发、原消息冲突、额外收款待对账及回滚，不接真实渠道 |
| MySQL 订单键与渠道交易键分别撞不同记录 | 两键指向同一记录才可比原金额、认定重投 | [双唯一键交叉冲突实测](#dual-unique-conflict) |
| PostgreSQL 通知唯一键 + 条件迁移 + 履约 Outbox | 只有通知 ID，按单限制履约。无法跨单认出换号重投的收款 | [PostgreSQL 实测](../../labs/postgres-payment-notify-idempotency/README.md)：真实行锁与持久化结果，不连支付宝等真实渠道或 Broker |
| PostgreSQL 交易号和通知号分别去重 | 有可信收款身份，一笔只付一单。按交易保留首次判定，遇锁要有重试预算 | [两单竞争和撞号回滚](#pg-trade) |
| MySQL 8.0 + Java：释库后登记迟到付款 | 订单、预留、待对账记录同库；只受理匹配的渠道证据，待对账不是发货或退款命令 | [MySQL 同库实测](../../labs/mysql-checkout-reservation/README.md#late-payment)：真实库存从旧单转给新单，旧付款重投只留一条待核查 |
| Redis 快速过滤重复请求 | 可缓解流量，但只靠临时缓存不能证明订单已入账，也不能覆盖同订单不同事件 ID | 候选，当前场景未验 Redis 与订单库联合 |

## 接入与核对

1. **回调入口**：先验签、检查渠道商户和币种，并以渠道合同定义的唯一范围定位事件。用精确十进制转换检查金额；不要把金额作为幂等键，也不要从 double 取支付金额。
2. **业务事务**：按订单锁定并核对状态、金额与币种。在 inbox 唯一写入后验证重投字段是否相同；同 ID 改字段保留旧记录并告警。只让 PENDING 迁移为 PAID，把待履约事件一起提交。已付收到另一有效通知时，MySQL 与 [PostgreSQL 交易号方案](#pg-trade)先比较同一范围内的交易号：同笔重投无新增副作用，另一笔匹配成功交易记录待对账；若渠道缺少可信交易号，不猜是否同一笔。已关闭的记录走[关闭状态核查](#closed-reconciliation)，不重开或重复履约。
3. **履约投递和对账**：以稳定事件 ID 给下游去重，不因为数据库 outbox 只有一行就宣称外部恰好一次。异常扣款和是否退款走渠道查单及授权后的核查，不能由本地状态独立决定。[订单到期竞争](order-unpaid-timeout.md) 与 [待发事件边界](shipment-outbox-event.md) 是分开的实测。

```sh
java labs/jdk-decimal-callback-replay/Verify.java
sh labs/mysql-payment-notify-idempotency/verify.sh
sh labs/postgres-payment-notify-idempotency/verify.sh           # 仅通知号
sh labs/postgres-payment-notify-idempotency/verify.sh --trade   # 同时核对交易号，含默认回归
```

**2026-12-09 MySQL**：8.0.46 / PyMySQL 1.1.2，托管 Linux x86_64。19.90 两个不同交易并行，第一笔落订单和一条待履约，第二笔只待对账；重投换通知 ID 也不多记交易，错金额/币种或交易换绑被拒；初次强制回滚无残留。不含真实渠道、业务扣款或履约。

**2026-12-08 自有云分别运行，不是联调**：JDK21.0.13.1 的金额例程规范19.90并拒异额和非法小数位；PostgreSQL17.8 / psycopg3.3.2 同 ID 重投只记一条履约、不同 ID 命中已付转待核查；强制回滚后重试才落一次待发记录，CLOSED 不被回调打开。未测试真实支付平台、退款、消息生产者或消费者。缺口见 [待办](backlog.md)。佣金计提与结算的去重是独立的账本边界，见 [佣金结算重放](commission-settlement-replay.md)。

<a id="pg-trade"></a>
## PostgreSQL 收到同一笔收款的两条通知，却指向两张同额订单，怎样避免两单都发货？

**建议怎么使用？** 确认渠道能给出稳定的交易号，且一笔收款只应归属一张订单时，在订单库同时约束交易号和通知号。例中 A、B 都应付 19.90 元。仅锁订单时，两次回调锁的是不同行。若又换了通知号，两个请求都能通过通知去重。按同一商户的收款交易 T1 再做一次唯一检查，第二张订单就无法拿同笔钱进履约。

**先核对归属。** 入库前要从可信渠道证据核对商户订单参考。数据库能阻止两单占用同一笔钱，无法判断先来的绑定是否正确。遇到证据冲突，暂停有争议的履约并查单，不自动改绑、退款或补发。合并付款、分笔凑足和多次捕获需要独立的金额分摊与收款身份，本例不适用。

| 情况 | 怎么选 |
| --- | --- |
| PostgreSQL 仅有通知 ID | 用[原例](../../labs/postgres-payment-notify-idempotency/verify.py)限制每单一次履约，已付后新通知转人工。无法跨订单识别同一收款 |
| PostgreSQL 有可信交易号 | 用[新表](../../labs/postgres-payment-notify-idempotency/trade.sql)与 [record](../../labs/postgres-payment-notify-idempotency/capture.py)。同笔换号追加通知，已付单另一笔收款只记一次待核查。代价是多一次唯一键竞争，须保留两种身份 |
| 已有 MySQL 订单库 | 沿用[同库双键路径](../../labs/mysql-payment-notify-idempotency/README.md)。需要区分大小写时核对[编号等价规则](#opaque-payment-keys)。两种数据库分别验证 |

回调适配层交给 `record` 已核验的成功证据。短事务锁订单、比对商户与应付金额，先登记交易，再登记通知。只有新交易对应待付单时才更新订单并写同库待履约记录。通知撞号必须回滚刚插入的交易。遇到锁超时则回滚后按原号有限重试，提交结果不明时重查原交易和通知。下游仍需按稳定业务键去重。

从仓库根目录用非 root 用户和 Python 3.13 运行 `sh labs/postgres-payment-notify-idempotency/verify.sh --trade`。[脚本](../../labs/postgres-payment-notify-idempotency/verify.sh)准备独立回环实例。[并发用例](../../labs/postgres-payment-notify-idempotency/verify_trade.py)应显示 A 已付、B 待付，H 等锁超时后按原号恢复。2026-12-22，macOS arm64、PostgreSQL 17.8、psycopg 3.3.2。见[依赖、业务核对及原始输出摘录](../../labs/postgres-payment-notify-idempotency/README.md#pg-trade)。输入为合成数据，未接真实支付渠道、发货或退款。

<a id="alipay-app-orderstring"></a>

## 支付宝 App 支付：生成支付串后查单不存在怎么办？

用 [EasySDK App Pay 离线例程](../../labs/alipay-easysdk-app-timeout/README.md) 把支付有效期写进签名串：EasySDK 2.2.3 支持 `Factory.Payment.App().optional("timeout_express", "15m").pay(...)`，每单取新客户端，支付金额参数单位为元。只生成 `orderString` 不代表交易已建，查单不存在也不能证明已签串被撤销。到期时先停止为该尝试发新串；对不存在、关闭应答未知或关单与支付竞争，按原商户订单号有界重查并对账。旧订单已释放预留时，合格的迟到回调走异常核查，不自动重开或履约。

SDK 签名是离线验证。[Java + MySQL 同库迟到收款例程](../../labs/mysql-checkout-reservation/README.md#late-payment)另用合成渠道结果验证：本地已释放且下一单已占库存，核对商户、商户单号、金额、币种与交易号后，只记一条待对账，不改原订单或新预留。未联调 SDK、支付宝实际交易、回调验签或退款。库存什么时候还、如何只还一次，见[订单到期关单](order-unpaid-timeout.md)。

<a id="closed-reconciliation"></a>

## 支付宝返回 TRADE_CLOSED，怎样区分未付款与已付全退？

**不要仅凭关闭状态关单。** [支付宝 App 支付文档](https://developer.alibaba.com/docs/doc.htm?articleId=106448&docType=1&treeId=204)列出了两种含义：未付超时、付款后全退。推荐先走渠道核查：核对订单、交易号、商户、币种、支付以及已完成退款证据。有匹配的证据且确认为未付关单，才交给[原来的条件关单流程](order-unpaid-timeout.md)重新判断；确认为全退则进入退款对账，不再次付款、发货或退款，不自动释放库存。缺证据、冲突或查询暂时失败时先保留原业务状态。不能根据本地 PENDING 或缺失付款时间认定未付。

- **单机测试或对账小工具**：用 [SQLite 对账分类](../../labs/sqlite-closed-payment-reconciliation/README.md)在同一事务保存每单的一条核查记录。如果现有系统使用 PostgreSQL，沿用上方事务与订单门禁思路，而不是额外引入 SQLite；这段规则未与上方 PostgreSQL 示例联调。
- **最小验证**：装 Python 3.12 后运行 `python3 -B labs/sqlite-closed-payment-reconciliation/verify.py`。2026-12-08 自有云 SQLite 3.53.1：仅状态留待查，确认未付与全退走不同分支；两个连接重放只留一条分类，回滚后重试保留一条，原订单和预留未被更新。异额、异币或其他交易不会放行。未连支付宝、未实测付款归还或外部工作流。

<a id="partial-close"></a>
### 关闭原因未明，原单金额或币种已确认不符，还能留在未付核查吗？

先比对同一交易的可信原单字段。只缺信息时继续查证，已核实的字段相互矛盾时转人工，不能继续沿用未付或全退核查。若只有关闭状态，仍不能推断付款结果。退款金额与原单金额不能混用。

用 [queue](../../labs/sqlite-closed-payment-reconciliation/verify.py) 合并分类。仓库根运行 `python3 -B labs/sqlite-closed-payment-reconciliation/verify_partial.py`。2026-12-28，SQLite 3.50.4 本机文件[实测](../../labs/sqlite-closed-payment-reconciliation/verify_partial.py)一分差异、币种冲突、回滚后重试与双连接竞争。冲突重放后仍保留，订单与预留未改。[证据与历史复查](../../labs/sqlite-closed-payment-reconciliation/README.md#partial)。未接实际渠道，未执行退款或关单。

<a id="order-review-change"></a>

### 已排进未付款核查，后来确认付款，怎样撤掉旧结论？

**让订单写入同时更新核查分类。** 如果两表同在 SQLite 文件内、订单号不变且使用普通 `UPDATE`，推荐[订单变更时转人工复核](../../labs/sqlite-closed-payment-reconciliation/README.md#order-review-change)。旧示例只在收到通知时更新分类，订单改为已付或改绑交易后，弱通知重放仍可能返回未付核查。该问题不同于[到期扫描关单](order-unpaid-timeout.md)或[释库后登记迟到收款](../../labs/mysql-checkout-reservation/README.md#late-payment)。

- 新库先核对[当前同步写入限制](#order-sync-replace)，再用[示例的 SCHEMA、queue 和触发器](../../labs/sqlite-closed-payment-reconciliation/verify.py)。交易号、币种、分币金额或状态改变，已有未付或全退核查在同一事务变为 `CONFLICT`。疑似缺单先[核对独立清单](#order-manifest-upgrade)。旧库缺少原证据快照，`install_guard` 首次升级会把这两类历史结论都送人工，需评估复核量。核查写失败也会影响本地记账，保留支付凭据并经核对后重试。
- 仓库根运行 `python3 -B labs/sqlite-closed-payment-reconciliation/verify_changes.py`。2026-12-16，macOS arm64、CPython 3.13.7、SQLite 3.50.4，[实测脚本](../../labs/sqlite-closed-payment-reconciliation/verify_changes.py)核对付款前后、改绑、强弱通知重放、争写重试和升级回滚。新读事务看到已付、冲突，预留仍为 3。WAL 旧读事务仍能看到旧分类，执行前须结束旧快照并重新核对。未验证撤回已领任务、跨库更新、真实渠道或人工结案。

如果问题是已付款后多条售后申请会不会超过实付，而不是支付回调是否触发履约，见[同笔付款的部分退款额度](partial-refund-budget.md)。


<a id="order-sync-replace"></a>

### 整行同步订单后，对账页重开仍显示未付，另一单还消失了？

**先查同步 SQL。** 结束旧读事务后仍然不对，检查同步程序是否用 `INSERT OR REPLACE`。同号覆盖可能留下旧核查，异号占用同一交易号还可能移除没有核查记录的原单。仅看外键是否报错不能排除漏单。

- 本地 SQLite 允许保留历史订单、能统一写入方式时，采用[新单检查两个键，付款按原交易条件更新](../../labs/sqlite-closed-payment-reconciliation/README.md#order-sync-replace)。[触发器和升级入口](../../labs/sqlite-closed-payment-reconciliation/verify.py)会拒绝重复插入、改订单号、物理删除和抢占别单交易号。订单同步只写业务列。碰到重复付款，用 [sync_paid](../../labs/sqlite-closed-payment-reconciliation/verify_replace.py) 重读核对，不能直接忽略重复键。须兼容原有 UPSERT 或物理清档的系统不适用。只是旧快照则先按[普通更新路径](#order-review-change)重新读取。
- 旧库暂停写入和消费，保留备份。疑似缺单时用[独立清单核对后再升级](#order-manifest-upgrade)。已核实订单完整时才直接运行 `install_guard`。仅有更新触发器的旧版也需清查。批量失败整笔回滚，锁冲突重试时再核对订单和交易。
- 仓库根运行 `python3 -B labs/sqlite-closed-payment-reconciliation/verify_replace.py`。2026-12-18，macOS arm64、CPython 3.13.7、SQLite 3.50.4，同号和跨单覆盖均被拦截。正常确认付款后旧分类转人工，预留仍为 3，另一单仍在。实测升级回滚和争写重试，未接真实支付渠道、库存或跨库任务。

<a id="order-manifest-upgrade"></a>

### 支付核查库总数、总额和外键都对，怎么查出少了哪张原单？

**解决什么业务问题？** 同步时另一张等额订单占了旧交易号，原单又从未进入核查队列。外键不会报错。只看升级脚本返回的转人工条数，也不知道谁丢了。

**建议怎么使用？** 单商户、小型 SQLite 核查库能停写且有同一截止批次的独立全量清单时，在候选副本上把原单核对和升级放入同一写事务。没有可信清单时先保留现场核查。已确认原单齐全、只想阻止新覆盖时看[同步写入约束](#order-sync-replace)。在线回调重投另看[通知和交易去重](#pg-trade)。

- 停旧导入和消费，保留备份。 WAL 库不要只拷主文件，先看[迁移候选漏了最后付款](#sqlite-wal-handoff)。[清单入口](../../labs/sqlite-closed-payment-reconciliation/order_manifest.py)先核对商户、截止批次、文件摘要和行数。取写锁后按原文订单号双向找缺单、多单及交易号、币种、分币金额、付款状态和预留量差异。对齐才调用[安装保护与清查](../../labs/sqlite-closed-payment-reconciliation/verify.py)，提交前再核对。
- 任何差异都阻断切换，不自动补单。锁忙或进程退出时，确认写入已冻结，重新打开候选库完整复核。之后发生付款要对齐新批次，不能照旧快照退回状态。原库、清单一起回退时本方法无法发现。
- 仓库根运行 `python3 -B labs/sqlite-closed-payment-reconciliation/verify_manifest.py`。见[依赖、接入、SQL 和输出](../../labs/sqlite-closed-payment-reconciliation/README.md#order-manifest-upgrade)及[对照与进程退出断言](../../labs/sqlite-closed-payment-reconciliation/verify_manifest.py)。
- 2026-12-23 在 macOS arm64、CPython 3.13.7、SQLite 3.50.4 实测。两边都是 5 单、9950 分，仍识别出缺少 `other`、多出 `extra`。独立备份升级在提交前退出后可重试，两条旧结论转人工，重复升级保留新核查。只验合成清单和本机数据库，未接真实支付、库存、上游封账或自动补单。

<a id="signed-notify-order-match"></a>
## 支付宝回调验签通过，仍不能直接标记已付款

**解决什么问题？** 一个正确签名的通知可能不是当前应用、收款方、订单、付款状态或金额。验签只能说明这组字段确由持有对应私钥的一方签过。

**建议怎么使用？** 回调入口用服务端选定的渠道公钥调用 EasySDK `verifyNotify`，再对照该入口受理的应用与签约收款方，校验状态和金额格式。将验证过的证据传给 MySQL 事务，按可信商户及订单核对预期实付和币种，然后处理通知与交易两层幂等。先提交再确认成功；字段不匹配不改变订单、账本或履约。异常处理和响应文本要依当前渠道协议配套，不从客户端表单选择受信任配置。

[联调步骤与结果](../../labs/mysql-payment-notify-idempotency/README.md#signed-notify-order-match) · [实际 EasySDK 验签](../../labs/mysql-payment-notify-idempotency/VerifySigned.java) · [入账桥接实测](../../labs/mysql-payment-notify-idempotency/signed_bridge.py)。合成签名联调中，改签名后金额、错误签名者、另一个有效签名应用或收款方均不入账；有效签名但异额或商户归属不符的订单同样不入账。正确付款与两类重放只产生一笔交易、一条待履约。未接生产平台及真实回调 HTTP。

<a id="opaque-payment-keys"></a>

## 交易号只差大小写，为什么被 MySQL 当重投？

若渠道合同按原字节区分，用 `VARBINARY` 保存通知号与交易号，并按渠道和商户维持两套独立唯一键。不要把同额或显示相近当同一笔；已付订单识别出另一笔后入待对账，不再履约。先核实渠道的等价规则，不能假定每个平台都允许这类号码。

[MySQL 唯一键和两层入账对照](../../labs/mysql-payment-notify-idempotency/README.md#opaque-payment-keys) · [运行例程](../../labs/mysql-payment-notify-idempotency/verify_opaque_keys.py)：忽略大小写的旧索引发生碰撞，按字节后第二笔待对账、仍只有一条原单履约；未测真实渠道或线上迁移。

<a id="settlement-vs-cash-filter"></a>

## 订单金额为零，是否就是还没完成？

不是。默认零、明确零、缺失金额和可信结算证据需要分开。**查订单进度用可信结算结果，查现金金额才按正数、记零、未知分组。** 用 MyBatis XML 的两组独立 `AND` 条件与会员范围组合。无可信记录进入历史未知，不能从金额反推出待支付。正数不等于退款后的净实付，零也不自动是已核实的无现金结算。

[接入与运行](../../labs/mybatis-mysql-order-settlement-filter/README.md) · [启动](../../labs/mybatis-mysql-order-settlement-filter/verify.sh) · [DDL](../../labs/mybatis-mysql-order-settlement-filter/schema.sql) · [Mapper](../../labs/mybatis-mysql-order-settlement-filter/Orders.xml) · [接线](../../labs/mybatis-mysql-order-settlement-filter/run.py) · [断言](../../labs/mybatis-mysql-order-settlement-filter/Verify.java)。真实 MyBatis 3.5.19 和 MySQL 8.0.46 实测，零现金完成、默认零未完成、正额冲正、金额未知但有完成证据各走不同分支。仅合成列表筛选，不用于改订单或触发履约。

<a id="dual-unique-conflict"></a>

## 重投时订单号匹配甲行、渠道交易号匹配乙行，可以更新吗？

不能。MySQL 多唯一键的 upsert 可能只选一条错误记录并改状态。真实对照 O1/T2 让某一笔错误推进；改用普通 INSERT，1062 后锁读两个唯一键，交叉或单边匹配直接拒绝。原两单保持 AUTHORIZED；独立正常 O3/T3 才写一次履约待办，原样重投不增加，改额拒绝。未接真实支付渠道。

[接入和命令](../../labs/mysql-payment-dual-unique/README.md) · [运行脚本](../../labs/mysql-payment-dual-unique/verify.sh) · [实际 MySQL 状态对照](../../labs/mysql-payment-dual-unique/check.py)


<a id="sqlite-wal-handoff"></a>

## 对账库复制后能打开，最后一笔付款怎么没了？

**解决什么问题？** SQLite WAL 中已有提交但还没写回主文件。只复制主文件可能让候选库回到旧状态；结构检查不报错也不能证明截止批次完整。

**建议怎么使用？** 切换前暂停旧写入和核查消费，使用 SQLite Online Backup 生成独立候选，再按计划的商户和截止批次用[独立权威清单](#order-manifest-upgrade)逐单验收。旧备份和旧清单互相对得上也不能覆盖新状态。失败留原库，不自动补款或释放库存。

[接入与复现](../../labs/sqlite-closed-payment-reconciliation/README.md#wal-handoff) · [实测代码](../../labs/sqlite-closed-payment-reconciliation/verify_wal_handoff.py)。SQLite 3.55.0 实测主文件漏已提交订单且结构检查通过；备份保留已付与新单、不含未提交记录，通过核对后只升级候选。只验单机合成数据。

<a id="notification-key-width"></a>
## 通知号已经用了 VARBINARY，为什么还会把另一条当成重投？

**字节比较正确，不代表入库字节就没有被改。** 合成例中 `NOTICE01X` 超过 8 字节，严格会话里的 `INSERT IGNORE` 仍把它截成 `NOTICE01` 写入，后来合法的 `NOTICE01` 反被拒为重复。不能用受影响行数判断是否入库了原号。

入口按渠道合同校验编码后的长度，确保列容纳所有合法字节；使用严格会话和普通 `INSERT`。只对真实唯一键冲突按完整原键读回并比对内容，冲突不以重投回执掩盖。碰到旧库有截断历史，先对照权威原通知；扩列不会补回被吞掉的号。

[MySQL 实测与命令](../../labs/mysql-notification-key-width/README.md) · [警告、原键及交易对应关系断言](../../labs/mysql-notification-key-width/check.py)。合成收件箱，不涉及生产支付或退款。
