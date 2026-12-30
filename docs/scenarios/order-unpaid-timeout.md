# 未付款订单到期关单

## 解决什么业务问题？

订单保留库存 30 分钟，过期仍未付款时关闭并释放库存。支付与关单可能在同一刻竞争，扫描或消息也可能重复。期望是已付款不误关、未到期不提前关、同一笔库存不重复归还。

## 建议怎么使用？

如果订单和库存由同一个 MySQL 或 PostgreSQL 管理、可接受随扫描间隔和积压变化的触发延迟，先用**定时扫描 + 数据库条件关单**。扫描器只找候选 ID，条件更新决定是否真正关单；库存归还和状态落库在同一个事务中。不以调度器成功、取消 Future、消息送达或某次候选读到 PENDING 作为已关单的证据。

| 方案 | 适用条件与主要取舍 | 证据 |
| --- | --- | --- |
| 定时扫描 + MySQL / InnoDB 条件关单（推荐用于 MySQL 同库） | 扫描器找候选，关单事务重查条件；多 SKU 归还和关单同进退 | [MySQL 实测](../../labs/mysql-order-timeout/README.md)：8.0.46 真实行锁、多 SKU 回滚及 [8.4.13 已关但未释放的核查](#mysql-closed-holds)；另有 [有界分页补扫](../../labs/mysql-order-timeout/README.md#补扫遇到坏订单不要让同批后面的单一起卡住)，用[本机固定延迟执行器](../../labs/mysql-order-timeout/bounded_scan.py)验证坏单隔离 |
| Quartz JDBC 集群 + MySQL 条件关单 | 已有共享调度库，希望执行者退出时由在线节点接手。仍需独立补扫和幂等事务 | [双 JVM 接管与未请求恢复的对照](#quartz-peer-recovery)，含提交边界和接管前付款 |
| 定时扫描 + PostgreSQL 条件关单 | 不依赖消息系统；有重扫能力，延迟与扫描间隔、批量和积压有关 | [PostgreSQL 实测](../../labs/postgres-order-timeout-close/README.md)：已跑扫描 SQL 和本地事务，另测[整页库存锁超时后的续扫](#pg-shared-stock)、[多商品整单回滚](#pg-multi-sku)、[逆序死锁后有限重试](#pg-deadlock)和[原预留凭据核对与补缺](#pg-hold-receipt)。未接调度器 |
| JDK 定时检查 + SQLite 文件库 | 单机订单改期，定时器只触发，库内条件关单。须另行安排补扫 | [旧回调、库存失败回滚和补扫](#revised-deadline) |
| JDK 进程内定时检查 | 单实例预览、可丢本机定时器的场景；重启丢本机待执行任务，不能单独作商城可靠关单 | [JDK 实测](../../labs/jdk-scheduler-replace-timeout/README.md)：实际执行器队列与取消，同进程内订单状态夹具，不是数据库验证 |
| JetStream 一次排程 + MySQL 扫描兜底 | 已有 NATS 且希望接近到期触发；Broker 定时唤醒，独立补扫处理漏发、迟到和停机，共用同一关单事务 | [真实 NATS + MySQL 联调](../../labs/nats-mysql-order-timeout/README.md)：到期、重投、漏发、停机后迟到唤醒 |
| RocketMQ DELAY + MySQL 扫描兜底 | 已有 RocketMQ；消费者负责及时唤醒，未发送的订单由扫描补扫。先复用同一幂等关单事务 | [真实 RocketMQ + MySQL 联调](../../labs/rocketmq-mysql-order-timeout/README.md)：到期、重投、重复、漏发；非云 ONS 或 Broker 宕机测试 |

### 接入位置

- 下单事务：记录库存预留、PENDING、到期时间。扫描服务：[MySQL scan.sql](../../labs/mysql-order-timeout/scan.sql) 或 [PostgreSQL 首页](../../labs/postgres-order-timeout-close/scan.sql)找候选。多页固定本轮截止点，PostgreSQL 用[复合游标](#pg-shared-stock)续读。关单服务使用各自的条件更新重新验证到期及状态，仅按实际关闭的订单归还库存。支付服务：用自己的原子状态迁移竞争，不直接覆写关闭状态。
- 超时重跑：条件更新返回零行就不释放库存。若事务失败，关闭和释放一起回滚；重扫重新判断。
- 真实支付：对权威支付渠道已扣款但回调迟到、支付状态查询失败、关单后收到成功回调，明确进入渠道对账、退款或人工补偿。只有本地 UPDATE 条件不能替代渠道状态；这几条生产路径本实验未验证。订单和库存跨库时也不能使用单库事务结论。

支付宝 App 支付的签名串、渠道支付有效期和库存预留截止必须分开。[App Pay 查单不存在与迟到回调](payment-notify-idempotency.md#alipay-app-orderstring) 说明 EasySDK 怎么填有效期、为什么查询未找到不是关单依据，以及本地先释库时如何把晚到的收款交给补偿。[同库迟到收款实测](../../labs/mysql-checkout-reservation/README.md#late-payment)验证库存已被下一买家预留时，旧单的匹配付款证据只形成待对账，不把已关单改回已付。渠道证据是合成输入，不能替代真正查单。

支付宝 `TRADE_CLOSED` 同时可能表示未付超时或已付后全退；如果业务问题带这个状态，先看[支付状态对账](payment-notify-idempotency.md#closed-reconciliation)，不能用关闭状态本身触发本节关单或库存归还。

如果下单同时占用了优惠券，参见[同库关单退回原券](#timeout-coupon-return)。

已有 Java 下单服务时，先用[同库生命周期实验](../../labs/mysql-checkout-reservation/README.md#下单和到期还库存用同一套表)串起结算和关单：两者共用订单 ID、库存及预留，不用另一套夹具替代真正的订单。实际同库代码见 [StockCheckout.java](../../labs/mysql-checkout-reservation/StockCheckout.java)。此路径验证重复关单、共享 SKU 的其它订单不受影响、以及关单后旧结算不重开，不是实际调度器或支付联调。

### 最小验证

```sh
# MySQL：Linux x86_64 非 root，Python 3.12、pip、curl、dpkg-deb
sh labs/mysql-order-timeout/verify.sh
# Java 下单和到期关单共用 MySQL 表，需 JDK 21
sh labs/mysql-checkout-reservation/verify.sh --lifecycle
# 坏单隔离与限制每次扫描量
sh labs/mysql-order-timeout/verify.sh --bounded-scan
# 已有 NATS 时可复跑一次排程 + 扫描组合方案
sh labs/nats-mysql-order-timeout/verify.sh
# 已有 RocketMQ 时可复跑 DELAY + 扫描组合（需要隔离网络）
sh labs/rocketmq-mysql-order-timeout/verify.sh
# PostgreSQL：另需 unzip 和 tar
sh labs/postgres-order-timeout-close/verify.sh
# 只看本机任务改期时，用 JDK 21
java labs/jdk-scheduler-replace-timeout/ReplaceTimeoutCheck.java
```

**2026-12-08 分别实测，不是联调。** MySQL 8.0.46 / InnoDB：真实等待下支付先赢 7/11 不变、关单先赢只归还到 10/15；第一 SKU 后失败两种库存和订单一起回滚，下一扫成功。 PostgreSQL 17.8 / psycopg 3.3.2：支付先赢 PAID、库存保留7；关单先赢 CLOSED、库存7→10一次；事务回滚仍待支付/7，重试才恢复3；较晚到期不关。真实行锁竞争由另一连接观察。OpenJDK 21.0.13.1：改期100次默认队列101、移除取消任务后1；已启动的旧检查不关闭已支付的本机夹具。上述单组件实验没有真实支付或 Broker；另行做过 [JetStream 2.15.3 + MySQL 联调](../../labs/nats-mysql-order-timeout/README.md)和 [RocketMQ 5.3.4 + MySQL 联调](../../labs/rocketmq-mysql-order-timeout/README.md)。两种 Broker 证据分开，真实支付、实际持续调度、云版客户端等见 [待办](backlog.md)。更多证据见 [维护记录](../maintenance-log.md)。

<a id="mysql-closed-holds"></a>

## 未付款订单已关，库存没还，再补扫有用吗？

先核对状态、预留明细和可售量。若订单仍待付且符合到期条件，整单回滚后可由[补扫](#mysql-parallel-close)重试。若已关闭，再次执行条件关单会返回零行。此时用[已关订单预留核查 SQL](../../labs/mysql-order-timeout/closed-holds.sql)找出预留未释放或整单缺行的候选，核对真实流水后再决定补偿。不要直接重放库存加法。若已经扣款，先查[付款凭据与本地状态](payment-notify-idempotency.md#closed-reconciliation)。

[MySQL 关单代码](../../labs/mysql-order-timeout/run_lab.py)把订单、每个 SKU 的可售量和释放标记放在一个事务里。[退避入口](../../labs/mysql-order-timeout/retry_scan.py)只有确认成功才清理重试记录。尤其不要把更新语句放到 Python 的 `assert` 里，优化运行会跳过调用。

[2026-12-19 本机证据与命令](../../labs/mysql-order-timeout/README.md#release-integrity)使用 MySQL 8.4.13 和 PyMySQL 1.1.2。在仓库根运行 `python3 -B labs/mysql-order-timeout/verify_docker.py`。[两个解释器模式](../../labs/mysql-order-timeout/verify_docker.py)均[验证第二项未写入时的回滚、重试和历史核查](../../labs/mysql-order-timeout/release_checks.py)。支付先赢仍为 7/11，关单成功只归还一次到 10/15。没有自动修复历史库存，也未连接支付渠道。

<a id="close-backoff"></a>

## 一张坏单反复失败，按批扫描总卡在开头

**解决什么？** 有界扫描已经可以跳过一个坏单，但下一轮若仍从头重复尝试坏单，小批预算又会消耗在同一张单。不能靠把它标成已关闭来掩盖漏还库存。

**怎么用？** 给已确定的业务不一致做持久化退避，达到上限转待人工；关单前在事务内复核它仍到期且允许重试，修复后重新排入，走原来的幂等关单逻辑。同一事务锁订单和持久化失败记录；执行中的关单业务写入失败先回退，未知错误则整体回滚。若接受更简单的方式，可以先用[有界分页补扫](../../labs/mysql-order-timeout/README.md#补扫遇到坏订单不要让同批后面的单一起卡住)让后续候选前进，但它不会跨轮记住坏单退避。

[MySQL 退避实测](../../labs/mysql-order-timeout/README.md#close-backoff) · [代码](../../labs/mysql-order-timeout/retry_scan.py)。`sh labs/mysql-order-timeout/verify.sh --backoff` 验证页大小 1 正常单仍能处理、第三次失败进入人工、修复只还一次库存。使用受控时间和合成预留，未接消息、平台调度或实际告警。

<a id="timeout-coupon-return"></a>

## 关单退券：旧关单重试不能退下一单的券

**解决什么问题？** A 未付超时退券，B 随即又用同一张券。A 的延时消息再来一次，不能把 B 的券退掉；也不能让过期券重新有效。

**建议怎么用？** 订单、会员券和预留库存同在 MySQL 时，在一笔短事务里按订单锁复核可关，退「会员券实例 + 原订单 + 占用代次」，归还实际预留并关单。关单已经完成时返回原结果；首轮不匹配就回滚并对账。没有 MQ 可用扫描，已有 MQ 可作到期唤醒，均复用同一入口；已有券服务跨库时需另做可重试补偿，不能直接照搬同库事务。

[运行命令与实测结果](../../labs/mysql-timeout-coupon-return/README.md) · [事务源码](../../labs/mysql-timeout-coupon-return/lifecycle.py)。2026-12-11 MySQL 8.0.46 实测 B 等 A 的券行锁，A 重投仍由 B 占券；回滚、已付/未知状态、原到期时间和同模板别的券均检查过。未联调外部支付、Broker、跨库或已付退款。只问券能否用、如何计算价格，走[限品优惠券门槛](coupon-scoped-threshold.md)。

<a id="wakeup-identity"></a>

## 关单提醒的目标订单与正文不一致，该信哪一个？

**不要用这条提醒选单。** 消费者在进入关单事务前核对目标与规范订单号，冲突或非规范编号走有限重投和告警。已到期订单由独立扫描从 MySQL 选出，按仍未付款的条件关单并归还库存。合法迟到提醒再查状态，不重复释放。能接受扫描延迟时可单用扫描，已有 JetStream 且希望更及时触发时再加消息。若问题出在告警工单的事件内容，见[同号异文](#ticket-conflict)。

2026-12-19，JetStream 2.15.3 与 MySQL 8.4.13 联调。目标 11、正文 13 的真实排程和正文 011 的直投各两次被拒绝。待确认归零时两单仍待付，后续 14 正常关闭，分页补扫才关闭 11、13，库存各从 7/11 到 10/15 一次。两处编号一致不能证明发布者身份，未联调外部支付。

[依赖、运行命令和双模式证据](../../labs/nats-mysql-order-timeout/README.md#wakeup-identity) · [接入与补扫](../../labs/nats-mysql-order-timeout/integration.py) · [异常与恢复](../../labs/nats-mysql-order-timeout/verify_wakeup.py) · [本地入口](../../labs/nats-mysql-order-timeout/verify_docker.py)

<a id="max-deliver-scan"></a>

## JetStream 重投耗尽，已无待确认，但订单没关

`MaxDeliver` 是消费者消息上限，不是业务终态。用耗尽告警定位原序号，MySQL 按订单和原到期时间独立补扫，复用同一幂等事务；不能把告警当作可靠死信队列或强制关单。临时错误恢复后补做，持续错误走退避与人工。

[真实 JetStream＋MySQL 告警、库存结果与命令](../../labs/nats-mysql-order-timeout/README.md#max-deliver-scan) · [验证代码](../../labs/nats-mysql-order-timeout/verify_max_deliver.py)：两次回滚后无第三次投递；补扫关闭一次，后续重放不再释放库存。

<a id="advisory-store"></a>

## 关单告警处理器离线，重启后还能查到哪笔订单失败吗？

**要追查失败，在到期消费开始前用独立文件流保存耗尽告警。要补关订单，继续按 MySQL 的到期订单扫描。** 仅在线订阅适合即时提醒，事后建流不会补录。已有 JetStream 并需要离线复核时才增加存储和保留策略。只需补漏且能接受扫描延迟时，用定时扫描即可。

- 告警处理器重启后，按原流、消费者和事件的 `stream_seq` 查到期消息正文。同名流重建或正文缺失时，单凭告警不能确认订单号。保留核查线索，不据此直接关单或重复归还库存。
- 订单扫描与消息消费复用同一条件事务，先核实到期和付款状态。真实扣款有疑问时先走[支付对账](payment-notify-idempotency.md#closed-reconciliation)。告警流没有代替业务补偿，也没有自动重投死信。

从仓库根执行 `sh labs/nats-mysql-order-timeout/verify.sh --advisory-store`。2026-12-15，JetStream 2.15.3 与 MySQL 8.0.46 联调。建流前的 1 条告警未补录，建流后离线期间存下 2 条。停机时补扫关掉全部 3 单，每单库存仅从 7/11 回到 10/15 一次。正常重启后读回 2 条告警，主动删除的那条原消息无法定位到订单。此处仅验证离线复核，未测掉电或集群。持久工单见[告警重投](#incident-ticket)。

[运行与证据](../../labs/nats-mysql-order-timeout/README.md#advisory-store) · [告警留存和复核](../../labs/nats-mysql-order-timeout/verify_advisory_store.py) · [独立补扫](../../labs/nats-mysql-order-timeout/integration.py) · [启动脚本](../../labs/nats-mysql-order-timeout/verify.sh)

<a id="incident-ticket"></a>

## 关单失败告警写工单时进程退出，重投会漏建或重复建单吗？

**解决什么业务问题？** 关单提醒重投耗尽，告警已进文件流。值班程序可能在工单提交前退出，也可能写完工单却没来得及确认消息。源流重建后，旧序号甚至会查出另一笔完全正常的订单。

**建议怎么使用？** 需要值班分派和保留处理进度时，用 JetStream 保留告警并重投，用 MySQL 按来源和事件 ID 存工单，核实已提交再确认。比[离线复查](#advisory-store)多一张表、一个持久消费者和冲突处理。只要求逾期订单最终收回库存、能接受扫描间隔时，可直接用订单表补扫。消息能让检查更及时，两条关单路径仍共用同一套付款状态、到期时间和库存条件事务。

1. 告警消费入口接[工单表](../../labs/nats-mysql-order-timeout/incident.sql)和[写入与确认](../../labs/nats-mysql-order-timeout/incident.py)。同一事件字节相同则保留已有状态，异文默认暂停确认。允许留证后继续时见[冲突隔离](#ticket-conflict)。不同事件可能对应同一故障。
2. 原流身份不明时，工单只记线索，订单号留空。实测同名重建后 11 号的旧告警按序号读到了 13 号。需要独立可信的历史映射才能关联，勿按新正文关单或发起补偿。实际补关仍由[订单扫描](../../labs/nats-mysql-order-timeout/integration.py)发起，扣款状态未知先[对账](payment-notify-idempotency.md#closed-reconciliation)。
3. 在仓库根运行 `sh labs/nats-mysql-order-timeout/verify.sh --incident`。[启动脚本](../../labs/nats-mysql-order-timeout/verify.sh) · [进程退出与重投断言](../../labs/nats-mysql-order-timeout/verify_incident.py) · [配置和结果](../../labs/nats-mysql-order-timeout/README.md#incident-ticket)。2026-12-15，单节点 JetStream 2.15.3 + MySQL 8.0.46 联调。两个不同告警各一单，重投不重置处理中状态，停 Broker 后两笔到期订单各归还一次库存。未验证自动找回原单、外部工单服务或集群恢复。

<a id="ticket-conflict"></a>

## 一条关单告警反复冲突，后面的工单都卡住了怎么办？

**解决什么业务问题？** 同一来源、同一事件 ID 的告警和已存工单原文不同。直接覆盖会丢失证据。若一次只能有一条未确认消息，持续重投这条告警又会挡住下一张工单。

**建议怎么使用？** 对已校验身份且允许先留证、后裁决的告警，可启用 MySQL 冲突隔离。先完整保存两份原文，提交或核实已有证据后再确认消息。如果业务要求严格按序裁决，保留[默认暂停确认](#incident-ticket)，接受后续告警等待。只求订单最终收回库存，可用订单表扫描，无需引入告警工单。

1. 在[工单表](../../labs/nats-mysql-order-timeout/incident.sql)后建[冲突表](../../labs/nats-mysql-order-timeout/quarantine.sql)。JetStream 告警消费者调用 [handle](../../labs/nats-mysql-order-timeout/incident.py) 并显式传 `quarantine_conflicts=True`。重投先按来源、事件 ID 和新正文摘要定位，再逐字节核对双方原文。隔离失败、证据不符、格式错误均不确认。
2. 原工单和隔离记录分别保留人工进度。确认告警只允许消费继续，不能裁决哪份内容正确。订单仍由[独立扫描](../../labs/nats-mysql-order-timeout/integration.py)核实到期和付款状态，扣款结果未知先对账。
3. 运行 `sh labs/nats-mysql-order-timeout/verify.sh --quarantine`。见[启动脚本](../../labs/nats-mysql-order-timeout/verify.sh)、[故障与状态断言](../../labs/nats-mysql-order-timeout/verify_quarantine.py)和[配置、命令与证据](../../labs/nats-mysql-order-timeout/README.md#ticket-conflict)。2026-12-15，单节点 JetStream 2.15.3 + MySQL 8.0.46，实测写入失败未确认、断线后只保留一条隔离记录、第二条告警正常建单。异文由预置工单制造，未测人工裁决。缺少事件 ID 时另见[按归档位置留证](#unidentified-alert)。

<a id="unidentified-alert"></a>

## 坏告警没有事件 ID，卡住后续关单工单怎么办？

**解决什么业务问题？** 第一条告警解析失败或缺少 ID，单条在途的告警消费者反复收到它，后面订单的耗尽告警无法建单。需要先保留坏消息，再让后续工单继续。

**建议怎么使用？** 来源可信、每次新建归档流都能换用唯一新名、允许稍后复核时，可按归档位置留证。必须沿用流名时，先看[归档换代和迟到确认](#archive-generation)。缺少可信身份时暂停确认并人工排查。已有 ID 的[同号异文](#ticket-conflict)另有处理路径。若只需保证最终关单，优先独立扫描订单表，省去告警归档与复核成本。

1. JetStream 预先归档耗尽告警。[读取器](../../labs/nats-mysql-order-timeout/verify_incident.py)拉取后调用 [handle_delivery](../../labs/nats-mysql-order-timeout/unidentified.py)。[解析器](../../labs/nats-mysql-order-timeout/incident.py)将有效事件写入[工单表](../../labs/nats-mysql-order-timeout/incident.sql)，只对解码失败或指定结构缺 ID 的正文启用[隔离表](../../labs/nats-mysql-order-timeout/unidentified.sql)。
2. MySQL 以可信来源、归档流名和归档流序号定位原文。同文不同位置分别保留。重投核对主题、原因和字节，保留人工进度，提交后再 ACK。写入失败或证据冲突不确认。同名重建可能误合并，无法保证换名时禁用此路径。
3. 运行 `sh labs/nats-mysql-order-timeout/verify.sh --unidentified`，见[运行入口](../../labs/nats-mysql-order-timeout/verify.sh)、[断言](../../labs/nats-mysql-order-timeout/verify_unidentified.py)和[依赖、配置与实测输出](../../labs/nats-mysql-order-timeout/README.md#unidentified-alert)。2026-12-15，单节点 JetStream 2.15.3 + MySQL 8.0.46，四条人工坏报文独立留存，提交后断线重投未重复建记录，随后真实耗尽告警首次投递建单，积压归零。未验证人工裁决。
4. 工单仍未绑定订单。停止 Broker 后，[独立扫描](../../labs/nats-mysql-order-timeout/integration.py)才关掉订单 11，库存从 7/11 恢复至 10/15 一次。支付结果不明时先对账，不能凭坏消息释放库存。

<a id="archive-generation"></a>

## 告警归档流同名重建，怎样避免新坏消息沿用旧处理状态或被旧消费者确认？

**解决什么业务问题？** 关单提醒达到投递上限，值班系统从告警归档建工单。重建归档后，流名、序号、标签和损坏的原文都可能与旧记录相同。仅用旧键，新消息会被判为已处理。即使数据库分开留证，复用同名消费者时，旧请求的迟到确认也可能跳过新消息。

**建议怎么使用？** 能换名时优先用[每代唯一的物理流名](#unidentified-alert)。必须复用归档流名、能提前登记归档身份并独立管理消费者时，用[按代绑定的读取器](../../labs/nats-mysql-order-timeout/archive_generation.py)。仅需最终关单时保留独立补扫即可。若缺可信登记或连创建时间都一样，暂停确认并人工核对。

1. 部署时固定来源、流名、业务标签和服务端创建时间原串。JetStream 为每代预建独立持久拉取消费者。处理器只绑定已批准的消费者，写库前和确认前再核对归档身份。
2. 无 ID 的坏消息在 [MySQL 新表](../../labs/nats-mysql-order-timeout/archive_generation.sql) 按归档身份和序号[留证](../../labs/nats-mysql-order-timeout/unidentified.py)。同代重投核对原文，复用处理进度。有效事件仍按[来源和事件 ID](../../labs/nats-mysql-order-timeout/incident.py) 去重。两条路径都不能据此修改订单，原到期流同名重建后找错订单另看[工单关联边界](#incident-ticket)。
3. 在仓库根执行 `sh labs/nats-mysql-order-timeout/verify.sh --archive-generation`。见[故障注入与业务断言](../../labs/nats-mysql-order-timeout/verify_archive_generation.py)及[接入代码、核对 SQL 和实测输出](../../labs/nats-mysql-order-timeout/README.md#archive-generation)。相同序号 2 留下旧 REVIEWING、新 OPEN 两行。旧消费者的迟到确认不能推进新消费者的确认位置。

2026-12-18，macOS arm64，单节点 JetStream 2.15.3 与 MySQL 8.0.46 联调。用两条实际产生的告警重放和合成坏报文验证同名重建、提交后切换及重投。Broker 停机后补扫只关 11、13 号，各归还一次库存。未验同身份灾备克隆、未归档原文恢复、多主机或真实支付。

<a id="quartz-misfire-close"></a>

## Quartz 跳过了一个触发点，库存怎样补还？

已用 Quartz 时，让 Cron 负责触发，MySQL 事务负责关单和库存。真要补一次可以用 FireAndProceed，跳过旧点用 DoNothing；两者都不能替代独立补扫，也不能拿下一次触发时间当作本次已关单。要跨重启收回调度计划需另行选持久化存储；保留依赖数据库事实的补扫。

[联调说明](../../labs/quartz-mysql-order-timeout/README.md) · [Quartz Job 与业务断言](../../labs/quartz-mysql-order-timeout/Check.java)。运行 `sh labs/quartz-mysql-order-timeout/verify.sh`。真实 RAMJobStore 下错过触发，补跑的过期单关掉、跳过的仍占库；另触发补扫只关掉剩余一单，重放不增加库存，已付和未到期不动。不是 PowerJob、持久化调度或实际支付验证。

<a id="quartz-jdbc-close-recovery"></a>

## Quartz 关单进程被杀，重启会重复还库存吗？

**建议怎么用？** 已有单节点 Quartz，可用 MySQL JDBCJobStore 和请求恢复的 Job 找回中断执行。只回放原订单号，仍调用条件关单事务，不按 Quartz 是否报告成功决定是否还库存。持久化恢复处理的是执行中的任务；独立补扫仍覆盖未触发、未登记或长期失败后的到期单。

[联调、配置与命令](../../labs/quartz-mysql-order-timeout/README.md#jdbc-crash-recovery) · [恢复验证代码](../../labs/quartz-mysql-order-timeout/RestartCheck.java)。2026-12-14 实测实际强停并换 JVM：业务写入未提交则重启后关单并还两个 SKU；业务已提交、Quartz 尚未确认则恢复调用不再释库。两条路径最终库存均为 8 / 9。这组验证仅覆盖单节点重启，MySQL 保持在线。已有其他在线节点时，见[集群接管](#quartz-peer-recovery)。

<a id="quartz-peer-recovery"></a>

## Quartz 正在关单的节点退出，另一台能接手吗？

**解决什么业务问题？** 关单节点在归还两个 SKU 时退出，原进程短期内起不来。接手时这笔订单可能还占着库存、已关闭，或已经付款。

**建议怎么使用？** 已有共享 MySQL 的 Quartz 集群、希望存活节点主动接管正在执行的任务时，为该 Job 请求恢复，并让恢复调用重走原订单的条件关单事务。只要求最终补漏时，优先用[到期扫描](#mysql-parallel-close)。单机能等原服务重启时，见[单节点恢复](#quartz-jdbc-close-recovery)。尚未触发就错过计划，另查[错过触发点](#quartz-misfire-close)。

1. [调度配置与 Job](../../labs/quartz-mysql-order-timeout/RestartCheck.java)使用同一组 Quartz 表和调度器名、不同实例 ID、`isClustered=true` 和 `requestRecovery(true)`。只传原订单号。恢复时重新读业务状态，不能从调度表是否还有执行记录推算库存。
2. [MySQL 事务](../../labs/mysql-checkout-reservation/StockCheckout.java)只关闭到期且仍为 `PENDING` 的订单，按原预留归还库存。已经关闭或付款都不释放。未登记任务和未请求恢复的中断仍靠[独立补扫](../../labs/quartz-mysql-order-timeout/Check.java)。渠道扣款结果不明时先走[支付核查](payment-notify-idempotency.md)。
3. 在仓库根执行 `sh labs/quartz-mysql-order-timeout/verify.sh --cluster`。见[依赖、SQL 核账及四组输出](../../labs/quartz-mysql-order-timeout/README.md#jdbc-cluster-takeover)、[两节点断言](../../labs/quartz-mysql-order-timeout/ClusterCheck.java)和[强停时序](../../labs/quartz-mysql-order-timeout/run.py)。

2026-12-16，macOS arm64，Quartz 2.5.0 两个 JVM 共用一台 MySQL 8.0.46。提交前退出，存活节点关单并将可售库存从 5/5 还到 8/9。提交后退出，接管重放不再归还。若本地付款先提交，仍为 5/5。未请求恢复时，调度记录清掉后订单仍待付款，补扫才释放。未验证跨机故障、数据库切换、PowerJob 或真实渠道扣款。

<a id="pg-multi-sku"></a>

## 两单商品顺序相反，超时关单怎样避免只还一件或重复归还？

**解决什么业务问题？** 未付款订单的同一 SKU 可能拆成多行。两单以相反顺序预留相同商品，扫描与重复触发并发，第二件库存还可能锁超时。

**建议怎么使用？** 订单和库存同在 PostgreSQL、预留明细冻结且整单付款或关闭时，先按状态和截止时间尝试关单，再按 SKU 汇总本单数量，统一顺序更新库存并校验明细行数。整单提交后才算成功。锁超时回滚并补扫，付款先赢不释放，缺行报错后先核实原预留。总件数相同也可能错退，见[按原凭据逐行核对](#pg-hold-receipt)。单商品积压看[翻页续扫](#pg-shared-stock)，MySQL 多进程看[跳锁领取](#mysql-parallel-close)，已扣款先查[支付对账](payment-notify-idempotency.md#closed-reconciliation)。

[表和事务函数](../../labs/postgres-order-timeout-close/multi_schema.sql) · [调用 SQL](../../labs/postgres-order-timeout-close/multi_close.sql) · [逐单分页器](../../labs/postgres-order-timeout-close/paged_close.py) · [并发断言](../../labs/postgres-order-timeout-close/verify_multi.py) · [启动脚本](../../labs/postgres-order-timeout-close/verify.sh) · [依赖、接入、输出及恢复边界](../../labs/postgres-order-timeout-close/README.md#multi-sku)

运行 `sh labs/postgres-order-timeout-close/verify.sh --multi`。2026-12-18，macOS arm64、PostgreSQL 17.8、psycopg 3.3.2。两单并发和重复触发后 A/B 从 10/20 变成 18/25。另一单第二件超时仍是 18/25，重扫后为 20/28。已验证真实行锁、同库支付竞争和缺行回滚。本组未验证跨库、真实扣款、自动死锁重试或高并发吞吐。死锁重试另见下节。

<a id="pg-hold-receipt"></a>
## 到期未付款，但预留明细可能损坏，怎样避免退错货或重复补库存？

**解决什么业务问题？** 两行五件的总数没变，实际预留 A 两件、B 三件却被记成 A 四件、B 一件。另一单丢了一行，人工补缺还会和扫描或付款竞争。

**建议怎么使用？** PostgreSQL 同库整单关闭，有独立且冻结的实际占用凭据时，在订单锁内按行号、SKU、件数核对。错单回滚进复核名单，扫描继续。已有释放记录时先看[部分归还隔离](#pg-prior-release)。核准只缺行且原占用仍完整时，在一个事务里补缺并调用原关单函数。超时整单回滚，付款先提交则不补不还。明细可信时用[基础多商品方案](#pg-multi-sku)可省去凭据存储和比对。缺可信凭据、可能已部分归还或[支付结果存疑](payment-notify-idempotency.md#closed-reconciliation)时先对账。

[核对触发器与修复函数](../../labs/postgres-order-timeout-close/receipt.sql) · [分页与复核名单](../../labs/postgres-order-timeout-close/paged_close.py) · [恢复调用与并发断言](../../labs/postgres-order-timeout-close/verify_receipt.py) · [启动脚本](../../labs/postgres-order-timeout-close/verify.sh) · [依赖、接入与结果核对](../../labs/postgres-order-timeout-close/README.md#hold-receipt)

仓库根执行 `sh labs/postgres-order-timeout-close/verify.sh --receipt`。2026-12-20，macOS arm64、PostgreSQL 17.8、psycopg 3.3.2。首批七单待复核，下一页正常拆行单关闭。缺行补写遇库存锁超时仍保留原缺口，重试与扫描竞争仅将 A/B 从 13/21 加到 15/24。另一单超时后重试时付款先提交，预留仍缺一行，库存不变。等锁时被改错 SKU 的订单仍待付，同页好单正常关闭。未验证凭据来源、人工审批、真实支付和跨库释放。

<a id="pg-deadlock"></a>

## 多商品关单死锁回滚，准备重试时用户付了款怎么办？

**建议怎么使用？** 优先让所有写入方统一锁顺序。若另一条库存路径仍可能反向取锁，允许等下一轮时，可保留原来的异常上抛并从安全位置补扫。需要本页继续处理时，在 PostgreSQL [多商品关单](#pg-multi-sku)的[分页器](../../labs/postgres-order-timeout-close/paged_close.py)上显式传入 `deadlock_retry=DeadlockRetry(max_retries=1)`。只适合同库、整单原子提交且没有外部副作用的关单事务。

1. 收到 `40P01` 后确认整笔回滚并退出事务，退避再开新事务。仍用本次扫描原截止点重做[条件关单和库存归还](../../labs/postgres-order-timeout-close/multi_schema.sql)。本地付款已先提交时，订单不再待付，两种库存都不应增加。不可只重试第二件库存。
2. 一次额外尝试仍死锁则把该单列入 `deferred`，继续同页和后续页，下轮从头补扫。锁等待超时 `55P03` 直接延后。可通过策略的 `observe` 回调识别死锁次数和是否耗尽。持续延后须告警。预留缺行仍中止本页。提交结果未知先用新连接查订单和预留。已经关单后才收到扣款证据时，另查[MySQL 迟到收款登记](../../labs/mysql-checkout-reservation/README.md#late-payment)，不能直接重开。
3. 从仓库根运行 `sh labs/postgres-order-timeout-close/verify.sh --deadlock`。见[依赖、接入与逐单结果](../../labs/postgres-order-timeout-close/README.md#deadlock-retry)和[双向等待断言](../../labs/postgres-order-timeout-close/verify_deadlock.py)。2026-12-20，macOS arm64、PostgreSQL 17.8、psycopg 3.3.2。实测付款抢先后库存保持 12/23，连续两次死锁时 D4、D5 继续关闭，D3 后补一次。仅在临时会话控制检测时机，未验证真实扣款、跨库和持续负载。

<a id="pg-shared-stock"></a>

## PostgreSQL 到期关单反复读到同一百单，怎样处理后面的订单？

**解决什么业务问题？** 101 单同时到期，前 100 单归还同一个热门 SKU 时都等锁超时。只重查第一页，另一种商品的第 101 单也会一直占库存。只按时间翻页则会漏掉与页尾同刻到期的订单。

**建议怎么使用？** PostgreSQL 同库、每单一个 SKU、能容忍一段扫描延迟时，优先让单个扫描器按 `(expires_at, id)` 翻页，每单独立事务。即使整页都锁超时，也按最后读到的候选继续，下一次遍历从头补漏。代价是逐单提交和累计等待。MySQL 多个工作进程同时领单可看[并行领取](#mysql-parallel-close)。需要到期及时唤醒时可参考上面的消息路径，现有消息联调使用 MySQL，不能当成 PostgreSQL 联调证据。

1. [建表和索引](../../labs/postgres-order-timeout-close/schema.sql)限定预留指向库存行。调度入口把固定截止点交给[分页处理器](../../labs/postgres-order-timeout-close/paged_close.py)，[候选 SQL](../../labs/postgres-order-timeout-close/scan_page.sql)用时间与 ID 的组合保留同一时刻的下一单。
2. [条件关单与归还](../../labs/postgres-order-timeout-close/close.sql)重查付款状态和到期时间。锁超时整单回滚，付款抢先则不释放预留。除锁超时外的异常向上抛出，从已知安全位置重试。游标前补录、锁超时和进程退出都要靠后续从头重查，真实渠道已扣款则走对账。
3. 仓库根运行 `sh labs/postgres-order-timeout-close/verify.sh --paging`。见[依赖、接入片段与实测输出](../../labs/postgres-order-timeout-close/README.md#shared-stock-page)、[启动脚本](../../labs/postgres-order-timeout-close/verify.sh)和[并发断言](../../labs/postgres-order-timeout-close/verify_paging.py)。

2026-12-17，macOS arm64、PostgreSQL 17.8、psycopg 3.3.2。热门库存仍锁住时 P101 已关。P001 先付款，补扫只归还 99 件，热门库存从 7 增至 106。另两笔订单竞争同一库存行，分别归还 2 和 3 件，库存 20 变 25，重试不再增加。仅验证本地事务、轮次内续读与重新扫描，未测生产调度、吞吐、真实支付或跨库库存。

<a id="mysql-parallel-close"></a>

## 多个扫单 Worker 不等支付锁，下一轮仍要补扫

**建议**：订单和库存同在 MySQL 时，多个 Worker 可用到期索引和 `SKIP LOCKED` 每次领一单，领取、条件关单、还库存同事务。领取为空不是已扫完；下次从最早未关的到期单重查。库存锁仍可能阻塞，失败整体回滚。单扫吞吐足够时维持有界分页，不必为并发引入 Broker。

[运行和证据](../../labs/mysql-order-timeout/README.md#parallel-close) · [领取 SQL](../../labs/mysql-order-timeout/parallel-claim.sql) · [业务事务](../../labs/mysql-order-timeout/parallel_close.py)。真实 MySQL 8.0.46 验证支付锁暂跳过、多个 Worker 分开处理、单个 SKU 超时后全部回滚、下一轮补关但不误关已付订单。未验实际调度、支付渠道或跨库。

<a id="mysql-millisecond-deadline"></a>

## 还剩不到 1 秒，为什么扫描已经把未付款订单关了？

MySQL 用 `TIMESTAMPDIFF(SECOND, 截止, 检查时间)` 会把负的小数秒变为 0，不适合作到期判定。使用同精度的可信 UTC 时间直接比较，候选和写入都核对截止，且仍需重查付款。

[运行与证据](../../labs/mysql-order-timeout-millisecond/README.md) · [条件 SQL](../../labs/mysql-order-timeout-millisecond/close.sql) · [临界断言](../../labs/mysql-order-timeout-millisecond/check.py) · [隔离启动](../../labs/mysql-order-timeout-millisecond/verify.sh)。实测早 1 毫秒不能关，恰好到期才关；仅验证毫秒条件，不替代上文的库存和并发事务。

<a id="mysql-parallel-retry"></a>

## 到期第一单被锁、第二单预留缺失，怎么让第三单继续关？

两个失败原因要分开。补扫先读有上限的候选；在每个短事务里按订单主键跳过已有行锁，并复核到期和退避。被跳过的单不记失败，下轮再找；已确认预留缺行的单回退业务写入并持久化退避，正常单继续完成。单 worker 可用[单独退避](#一张坏单反复失败按批扫描总卡在开头)；只想绕过占锁且数据可信，使用[快速领取](#mysql-parallel-close)。

[接入与命令](../../labs/mysql-order-timeout/README.md#parallel-retry) · [组合断言](../../labs/mysql-order-timeout/parallel_retry.py) · [事务](../../labs/mysql-order-timeout/retry_scan.py) · [启动](../../labs/mysql-order-timeout/verify.sh)。真实 MySQL 8.0.46：锁住的 1 没失败标，异常 2 进入退避，3 关单还库存；锁释放后 1 可关，核准修复后 2 只还一次。未接外部支付和调度服务。

<a id="busy-sweep"></a>
## 订单到期补扫遇写锁后停止，线程池还在运行

检查补扫自己的 ScheduledFuture。JDK 固定延迟任务抛出异常后不会继续执行。单机 SQLite 可对短时写锁设置有限等待，下一次重新查到期订单。连续失败达到上限时暴露异常，排查后重新登记一个任务。补扫沿用[版本条件和归还事务](#revised-deadline)。需要跨机接管时再比较 Quartz 等持久化调度。

2026-12-25，OpenJDK 25 与 SQLite 3.50.3 文件库实测，连续两次写锁冲突后任务停止，订单仍待支付。新任务首次遇锁，释放后关单一次，后续扫描为空。[周期任务实现](../../labs/jdk-scheduler-replace-timeout/RevisedDeadline.java) · [脚本与恢复证据](../../labs/jdk-scheduler-replace-timeout/README.md#busy-sweep)

<a id="revised-deadline"></a>
## 延长支付期限后，旧回调已经开始怎么办？

先在同一订单上递增截止版本并提交新期限，再替换本机定时器。回调携带登记时的版本。即使取消成功，仍须在数据库同时核对待支付、版本一致、当前已到期。只在更新成功时归还库存，失败则整笔回滚。补扫使用库里的当前版本。遇写锁后不再执行时查[周期任务状态](#busy-sweep)。需要跨实例调度时，比较上方持久化调度和消息方案。

[Java 与 SQLite 联调](../../labs/jdk-scheduler-replace-timeout/RevisedDeadline.java) · [脚本](../../labs/jdk-scheduler-replace-timeout/verify-revision.sh) · [命令与证据](../../labs/jdk-scheduler-replace-timeout/README.md#revised-deadline)。2026-12-25，OpenJDK 25 与 SQLite 3.50.3 单机实测，延期后未关单，归还库存失败后补扫成功，重开库仍只归还一次。没有接入外部支付。

<a id="pg-prior-release"></a>
### 未付款订单已部分释放，到期补扫如何避免重复加库存？

提前退库存后付款回调到达，先看[付款复核](#pg-payment-release)。同库存在提前归还时，用[释放记录和关单触发器](../../labs/postgres-order-timeout-close/receipt.sql)保护定时扫描与人工补缺。所有释放方先锁待付订单，在同一事务登记和归还。关单发现已释放记录就回滚转复核，原占用凭据不能单独证明剩余量。2026-12-30 PostgreSQL 17.8 [并发验证](../../labs/postgres-order-timeout-close/verify_receipt.py)中，提前归还 1 件后异常单不再加库存，邻单照常关闭。见[接入、命令和输出](../../labs/postgres-order-timeout-close/README.md#prior-release)。未验证跨库、历史凭据完整性及后续裁决。

<a id="pg-payment-release"></a>
## 订单仍待付，预留已释放还能标已付吗？

**解决什么业务问题？** 仓库提前归还部分库存后，订单状态仍为 PENDING。付款回调只比较状态就可能确认一笔无法足量履约的订单。

**建议怎么使用？** 若库存与订单同库、提前归还都有可信记录，在 [PostgreSQL 付款触发器](../../labs/postgres-order-timeout-close/receipt.sql)检查释放记录。命中时回滚本地状态变更并[保存付款复核记录](#pg-payment-decision)。无提前归还路径时，可沿用条件更新。定时扫描和延时消息都不能替代付款入口检查。

[竞争测试](../../labs/postgres-order-timeout-close/verify_receipt.py) · [命令和核对步骤](../../labs/postgres-order-timeout-close/README.md#payment-release)。2026-12-30 PostgreSQL 17.8 单机实测。PENDING 仅表示本地未确认，禁止据此推断渠道未扣款或引导再次支付。

<a id="pg-payment-decision"></a>
## 库存已退付款复核漏单，怎样避免支付回调重发重复建复核单？

**解决什么业务问题？** 库存已部分归还，付款更新被拒绝。如果只在内存返回复核结果，服务中断后可能无据可查。同一交易的多次通知只应留一条记录，同一订单的第二笔实收则要单独核实。

**建议怎么使用？** 已确认实收且订单和库存同库时，用 [PostgreSQL 交易记录](../../labs/postgres-order-timeout-close/receipt.sql)保存首次处理结果。在 [record_payment](../../labs/postgres-order-timeout-close/verify_receipt.py) 外层事务提交后才确认接收。已有可靠收件箱的项目可复用其唯一键和事务，避免两处重复派单。仅凭订单号无法区分重发和第二笔实收。

[运行、复核查询与证据](../../labs/postgres-order-timeout-close/README.md#payment-decision)。2026-12-30 PostgreSQL 17.8 本机验证。渠道事件为测试输入，未联调扣款、审批或退款。
