# 发货落库后发布事件，避免事件与数据库件数不一致

## 解决什么业务问题？

发货服务保存了 3 包，每包 4 件。旧数据库在插入后由触发器算出 12 件，但写接口拿到的返回值还是初始的 0。若直接发送读到的值，看板会收到 0 件；若业务与事件分开提交，失败还可能只留下一边。期望是已提交明细和待发事件数量一致，未提交的待发记录不能被投递端读到。

## 建议怎么使用？

先保证**业务行和待发事件（Outbox）在同一数据库事务内写入**。如果旧表依赖 AFTER 触发器，只用 RETURNING 的稳定主键定位该行；在同一个连接重读最终件数，按读回值写待发事件，再提交。投递端只读已提交记录。每条事件设计稳定 ID，消费端按该 ID 幂等。数据库里有一条待发记录不等于消息已经送达。若问题是同一份出库 JSON 带两个运单号，先看[发布前原文校验](#warehouse-json)。

| 方案 | 适用条件与取舍 | 已验证与未验证 |
| --- | --- | --- |
| SQLite + Outbox，写后按主键重读 | 本地或边缘应用使用 SQLite，旧逻辑由 AFTER 触发器改业务字段 | [SQLite 实测](../../labs/sqlite-returning-trigger-outbox/README.md)，核对旧读值 0、正确事件件数 12、提交前不可见。另验[登记回包丢失与换规格重传](#producer-replay)。未发送消息 |
| MySQL Outbox + JetStream 轮询投递 | 已有 MySQL 和 NATS，不另起 CDC；短事务领取、收到 PubAck 后按代数标记，消费者用 Inbox 判重 | [真实组件联调](../../labs/nats-mysql-shipment-outbox/README.md)：落库回滚、发布确认与标记之间的重试、消费重投及同 ID 改额 |
| MySQL 行级 binlog + 下游 SQLite 事务 | 需要针对 MySQL Outbox 验证原始 CDC 和断点边界，而不引入消息代理；示例支持同一源的正常轮转，不支持源切换 | [真实 MySQL CDC + SQLite 联调](../../labs/mysql-binlog-shipment-outbox/README.md)：行事件中断、目标回滚和提交位点重读，未验证 Canal 或生产环境 |
| Canal Protobuf 编解码 + RocketMQ → SQLite 消费段 | 已采用 Canal MQ 二进制格式，要求多行变更及重投不多算；验证从真实 Broker 到 SQLite，发布端输入为夹具 | [消费段实测](../../labs/canal-rocketmq-shipment-replay/README.md)：同一 Entry 的 3+4 件，回滚、真实重投、新消息重发始终最终 7；未运行 Canal Server 或源端 MySQL |
| MySQL → Canal Server → RocketMQ → SQLite | 已有 Canal 与 RocketMQ，需验证真实源表的同事务多行进入目标库 | [真实源链路](../../labs/canal-rocketmq-shipment-replay/README.md#real-source)：3+4 同 Entry、回滚 99 不到达、后续 5 到达，最终 12；[只重启 Canal 的文件位点恢复](../../labs/canal-rocketmq-shipment-replay/README.md#source-restart)另测停机积压补读；[旧位点重发](../../labs/canal-rocketmq-shipment-replay/README.md#source-unflushed)给出两份 Broker 消息入账一次的证据；[新建空位点目录对照](../../labs/canal-rocketmq-shipment-replay/README.md#source-empty-meta)实测新消息到达但停机积压缺失；[从已核对旧位点补回漏发](../../labs/canal-rocketmq-shipment-replay/README.md#source-restore-meta)另验原消费组不变、漏件补齐且已入账事件重放不多记；不含 Broker 和数据库重启 |
| MySQL → Canal → RocketMQ 按库表分 Topic | 发货和库存消息有不同的消费方；采集过滤与默认兜底路由分开，规则由具体到宽泛 | [Flat JSON 路由联调](../../labs/canal-rocketmq-shipment-replay/README.md#source-routing)：三 Topic 核对 ID 和件数，宽规则在前会误投；没测云 ONS、跨 Topic 原子性或业务入账 |
| PostgreSQL Outbox + Debezium | 已具备 PostgreSQL 逻辑复制，需要将已提交 Outbox 转成带事件 ID 的变更记录 | [仓库历史实测](../../labs/debezium-postgres-outbox/README.md)：PostgreSQL 17.12、Debezium 3.2.7.Final，2026-11-27验证提交/回滚与进程内 SourceRecord；本轮未复跑，未验证 Kafka 或下游 |
| RocketMQ 事务消息 | 已采用 RocketMQ 且希望 Broker 对本地事务状态回查；依赖可靠事务回查记录，仍需消费幂等 | [官方事务消息说明](https://rocketmq.apache.org/docs/featureBehavior/04transactionmessage/)；本场景未联调，不等同于 SQLite 或 Debezium 方案 |

<a id="restore-canal-cursor"></a>

### 误用空目录后，已有备份能否恢复？

先查漏掉的事件是否到过 RocketMQ。未发布时，回退消费组无效；若有缺口之前的可信位点，同源同 destination 且所需 binlog 可读，保留两份现场目录，停掉误配置实例，再在独立目录恢复旧位点。下游用稳定事件 ID 判重，按缺口事件、已入账重放和最后核对标记分别验收。[可运行的同源恢复实验](../../labs/canal-rocketmq-shipment-replay/README.md#source-restore-meta)不适用于直接启动损坏的备份、换源或日志已清理。备份疑似截断时，先用[位点恢复前的校验门槛](../../labs/canal-rocketmq-shipment-replay/README.md#source-guarded-meta)比较独立清单的摘要、坐标与源身份；失败就停止，只有可信旧位点才进入同源恢复流程。

<a id="producer-replay"></a>

## 发货登记没收到回包，重传时包装规格变了

先区分仓库登记、消息投递和承运商开单。若仓库按首次成功提交时的规格结算，一票一行且保留原事件或[归档回执](#archive)，可在 SQLite 登记接口用[原号核对并返回首次件数](../../labs/sqlite-returning-trigger-outbox/register.py)。同号必须比原 SKU 和包数，即使总件数相等也不能放过改单。锁忙退避后重试整笔，事件和回执均无或件数不符先核查。若按贴标时刻计件，应另存贴标快照。

[2026-12-19 本机实测与命令](../../labs/sqlite-returning-trigger-outbox/README.md#producer-replay)和[中断及竞争用例](../../labs/sqlite-returning-trigger-outbox/verify_replay.py)覆盖 SQLite 3.50.4 文件库。3 包从每包 4 件变为 6 件，提交后退出再重传仍为 12 件，提交前退出再首次落库则为 18 件。已发未标记看 [MySQL 与 JetStream 重投](../../labs/nats-mysql-shipment-outbox/README.md)。若是承运商建单后没应答，转[按原引用查单](carrier-create-unknown.md)，本地登记回执无法证明承运商已接单。

## 接入位置与失败处理

1. **写入端**：数据库事务里写发货行，消费并关闭 RETURNING 结果，再用主键查最终业务字段，最后写 Outbox。若写任一项失败，不提交整个事务；不要在提交前直接发事件来补偿。没有 RETURNING 的 MySQL 方案在同一事务直接查询最终业务字段。
2. **投递端**：读取已提交 Outbox 或使用经过独立验证的 CDC。发送成功但更新“已发送”状态失败时，要允许重试并接受重复传输，消费端需去重；消息送达和业务消费完成应分别跟踪。
3. **Canal 恢复**：保持同一源、destination 和可读写的持久位点目录，先确认源 binlog 仍可读，再让 Canal 从保存的位点续读。不要用改到最新位点或重置消费组来处理发货缺口。按事件 ID 对照源、队列和业务入账；日志已清或换源须另定恢复和补数路径。若新消息正常但漏停机窗口，检查 `canal.file.data.dir` 和实际启动分支，不以 Broker 消费组重置替代源端补数。
4. **核对**：检查数据库明细里的实际件数与事件字段，而不是只比较行数。真实生产还需要验证回滚、重复投递、顺序、源数据追踪和幂等恢复。

```sh
python3 -B labs/sqlite-returning-trigger-outbox/verify.py
sh labs/nats-mysql-shipment-outbox/verify.sh
sh labs/mysql-binlog-shipment-outbox/verify.sh
sh labs/canal-rocketmq-shipment-replay/verify.sh
sh labs/canal-rocketmq-shipment-replay/verify.sh --source
sh labs/canal-rocketmq-shipment-replay/verify.sh --source-restart
sh labs/canal-rocketmq-shipment-replay/verify.sh --source-unflushed
sh labs/canal-rocketmq-shipment-replay/verify.sh --source-restore-meta
sh labs/canal-rocketmq-shipment-replay/verify.sh --source-routing
```

**2026-12-08 云端独立复跑**（Debian 13 x86_64 / CPython 3.12.16 / SQLite 3.53.1）：运单 000031 的 RETURNING 是 0，实际件数12，直接写事件错误为0；运单 000032 用稳定主键重读后，事件与业务行都为12；提交前另一连接不可见。这一 SQLite 示例没有连接 Broker。另有 [MySQL + JetStream 联调](../../labs/nats-mysql-shipment-outbox/README.md)实测消息重放只入 12 件；不承诺恰好一次投递或外部副作用。见 [待办](backlog.md) 与 [维护记录](../maintenance-log.md)。

[SQLite RETURNING 限制](https://sqlite.org/lang_returning.html#limitations_and_caveats) · [Debezium Outbox Router](https://debezium.io/documentation/reference/stable/transformations/outbox-event-router.html)

[同一源轮转与缺文件拒绝](../../labs/mysql-binlog-shipment-outbox/README.md#rotation)已用 MySQL 8.0.46 的真实日志和 SQLite 核对：新文件偏移更小也能续读，旧文件缺失则拒绝跳到最新位置；原始 [读写例程](../../labs/mysql-binlog-shipment-outbox/run_lab.py) 不属于 Canal、RocketMQ 或 GTID 联调。

<a id="late-commit-outbox"></a>

<a id="subject-collision"></a>
## 发货和撤销走不同主题，为什么撤销确认指向发货？

同一 JetStream 流的发布去重窗口内，两个主题共用运单号作为 `Nats-Msg-Id`，撤销可能被当成发货重试。先查回执的流名和序号并读回原消息。若两条消息都在流里，再查消费者过滤条件与 Inbox。

- 写 Outbox 时为发货、撤销分别保存独立事件 ID。多生产者要保证流内唯一。发布超时复用同一行的 ID、主题和正文。扩大窗口无法解决撞号，按主题拆流则要分别管理保留和消费进度。
- 发现回执对应其他事件时，暂停标记已发送，核对原始变更与下游是否已执行。确认缺失才用持久化的撤销事件 ID 补发。原消息已淘汰且去向不明时转人工对账。窗口外重发仍需消费端事务判重，按运单号判重会再次吞掉撤销。

2026-12-24 单机实测 NATS Server 2.15.3、nats.go 1.49.0。安装 Go 1.24+ 并将服务端放入 PATH，在仓库根目录运行 `sh labs/nats-jetstream-publish-dedup/verify.sh`。错用运单号只留发货，改用独立 ID 后两条都在，撤销重试仍为两条。未联调 Outbox、消费者和并发补发。[命令、输出与官方资料](../../labs/nats-jetstream-publish-dedup/README.md#subject-collision) · [脚本](../../labs/nats-jetstream-publish-dedup/verify.sh) · [入口](../../labs/nats-jetstream-publish-dedup/main.go) · [读回断言](../../labs/nats-jetstream-publish-dedup/scope.go)

## 发货 Outbox 按自增 ID 续扫，为什么少了一条晚提交记录？

自增号是分配顺序，不是提交顺序。A 先拿小号、B 后拿大号却先提交时，保存大号进度会漏 A。继续从未发＋租约到期的集合短事务领取，发给 JetStream 后按代数标记；下游按原事件幂等。不要用这个补漏方案承诺发货事件严格有序。

[运行和业务核对](../../labs/nats-mysql-shipment-outbox/README.md#late-commit-outbox) · [联调代码](../../labs/nats-mysql-shipment-outbox/verify_late_commit.py)。运行 `sh labs/nats-mysql-shipment-outbox/verify.sh --late-commit`。真实 MySQL + JetStream 验证：202 先投影为 12 件；以大号续扫看不到随后提交的 201，按待发状态补出 7 件，两笔各一条。非生产调度或多节点。

<a id="status-snapshot-revision"></a>

## 已签收又收到旧发货通知，当前状态不能退回

业务源每单生成修订号；当消息是完整状态快照，消费者用 MySQL 锁行按单比较版本，不按 JetStream 的投递顺序覆盖。旧修订不改，当前同版冲突落库待核对。需要逐条处理的增量或副作用不能用这个办法跳版本。

[接入、对照与运行命令](../../labs/nats-mysql-shipment-outbox/README.md#status-snapshot-revision) · [联调源码](../../labs/nats-mysql-shipment-outbox/verify_status.py)。真实 JetStream 重投、晚到的 v1、重复同版冲突实测；201 保持 v2 已签收，202 的 v1 正常显示。非实际承运商或生产快照源。

<a id="ordered-delta-gap"></a>

## 装箱增量乱序，缺第 2 条时先存第 3 条但不加件数

增量不能按最大版本覆盖。让消息携带每单连续序号，在 MySQL 同事务落收件箱、推进连续已应用位置和累计量，提交后再 ACK。收到未来号只入库、等待补齐。长期缺失按原序号核对，已有[同号异量](#delta-review)时继续暂停。Broker 是否已确认不代表件数已经更新。

[接入和业务核对](../../labs/nats-mysql-shipment-outbox/README.md#ordered-delta-gap) · [联调代码](../../labs/nats-mysql-shipment-outbox/verify_delta.py)。`sh labs/nats-mysql-shipment-outbox/verify.sh --ordered-delta` 实测 3→1→2 到达，累计 0→4→12，真实重投不多加。未实现实际补查、生产调度、集群或外部动作。

<a id="delta-review"></a>

## 装箱第 3 条先报 3 件又报 30 件，补到第 2 条能直接入账吗？

**建议先停在第 2 条。** 每条消息都是新增件数，先后顺序无法证明哪份正确。只要同号异量在入账前已登记，就先累计连续且无争议的部分。预先收到的第 4 条继续保存。拿到可信的装箱依据后，只确认一份，再依次处理后续记录。

- 只缺消息时，按[原序号等补齐](#ordered-delta-gap)。只有完整物流状态才适合[按修订号更新](#status-snapshot-revision)。如果两份数量确实都要加，源端应分配两个不同的业务序号。
- 在 JetStream 消费回调调用 [`accept`](../../labs/nats-mysql-shipment-outbox/delta_inbox.py)，MySQL 事务提交后再 ACK。用[待核对查询](../../labs/nats-mysql-shipment-outbox/delta_attention.sql)按发货单查到争议，审核入口调用同一模块的 `resolve`。两条路径都先锁这张发货单的累计行。候选已变就重新核对，失败回滚后重试，不能覆盖别人已提交的选择。
- 只拦截推进时数据库里已知的争议。入账后才收到的异量单列为 `LATE`，原数保留，交给业务核查。没有自动查底单、冲正件数或改运费的实测。

在仓库根运行以下命令。支持非 root 的 macOS arm64 或 Linux x86_64，需要 Python 3.9+、pip 和[对应系统工具](../../labs/nats-mysql-shipment-outbox/README.md#delta-review)。

```sh
sh labs/nats-mysql-shipment-outbox/verify.sh --ordered-delta
```

**2026-12-17 实测**　macOS arm64、MySQL 8.0.46、NATS 2.15.3 JetStream。冲突消息实际重投后待 ACK 为 0，业务累计仍停在 9 件。确认 30 件后加上第 4 条的 6 件，累计 45 件，下一处争议继续拦住第 5、6 条。两名审核者并发选择时只采纳一次。[运行断言](../../labs/nats-mysql-shipment-outbox/verify_delta.py) · [原版对照、复核流程和结果](../../labs/nats-mysql-shipment-outbox/README.md#delta-review)。输入和人工选择均为合成数据。

<a id="receipt-retirement"></a>

## 发货事件已发送，消息被淘汰后怎么补漏？

PubAck 只证明 Broker 接收过，不能当成下游入账。对一个必达投影，保留原事件可补发，直到核对下游同事务写入的持久 Inbox。若源和 Inbox 在同一 MySQL 实例，检查凭证和转入历史一起提交；回执缺失或内容不符，不移出重发区。

[命令与实测](../../labs/nats-mysql-shipment-outbox/README.md#receipt-retirement) · [归档事务](../../labs/nats-mysql-shipment-outbox/retire_outbox.py) · [真实消息淘汰、补发与回滚](../../labs/nats-mysql-shipment-outbox/verify_retire.py)。单 JetStream 容量测试中 A 确认后被挤掉，补发两次只记 6 件，下游凭证匹配才归档；未验跨库或多个投影。

<a id="retire-all-projections"></a>

## 发货看板已入账，但计费没收到，Outbox 能回收吗？

**不能只看第一个成功回执。** 同库时，将必达下游名单和发货事件在同一事务登记。看板与计费用不同的 JetStream durable，各自提交业务和回执再 ACK；归档任务核对原事件冻结的名单、回执身份与内容。只要求一个投影可用[单下游版](#receipt-retirement)。下游分库时不能套用同库事务，需要另外验证跨库持久回执和身份。

[依赖、命令与结果](../../labs/nats-mysql-shipment-outbox/README.md#retire-all-projections) · [表结构](../../labs/nats-mysql-shipment-outbox/projection-retirement.sql) · [业务接入](../../labs/nats-mysql-shipment-outbox/projection_retirement.py) · [联调断言](../../labs/nats-mysql-shipment-outbox/verify_retire_all.py)。真实 MySQL 8.0.46＋JetStream 2.15.3 验证，看板先记 6 件后消息被挤掉，缺计费回执的原件不归档；计费失败回滚后重投，两边各记一次 6 件。未验跨库、实际计费或线上补发调度。

<a id="postgres-notify-batch"></a>

## 同批三票发货只收到一个 NOTIFY，怎样不漏另外两票？

**把通知当叫醒信号，待发表才是权威。** PostgreSQL 同一事务的同频道同载荷通知可合并，不能拿一次通知对应一票。注册监听后查待发，收到通知继续按有上限的批次扫描，同时留定期补扫。被锁记录不能算结清；实际跨服务交付仍应有持久身份和确认。

2026-12-19 PostgreSQL 17.8：一条通知对应三票，按通知只处理一票会剩两票；补扫全入本库回执。跳过被锁的 104 后，即便无新通知，下一次扫也能补齐。[依赖与接入](../../labs/postgres-shipment-notify-batch/README.md) · [批次 SQL](../../labs/postgres-shipment-notify-batch/drain.sql) · [断言](../../labs/postgres-shipment-notify-batch/verify.py)。 如已有历史回执导致整批回滚，见[按票核对与差异隔离](#postgres-batch-review)。

<a id="postgres-batch-review"></a>

## 补扫发货待办总报主键重复，怎样让后面的正常单继续？

**解决什么业务问题？** 旧待办重新导入后，队首已有本库回执。反复重试整批都会回滚，忽略冲突又可能把待办 2 件和回执 9 件当成同一笔正确履约。

**建议怎么使用？** PostgreSQL 同库、每票独立、允许争议票等待核查时，有限批量领取，插入缺失回执，再逐票比较。未完成待办保证没有旧回执时，可用[简单批次](#postgres-notify-batch)。只有单票并发可见性问题时看[下一条语句查回执](#pg-receipt-statement-snapshot)。独立计费库要[核对下游真实回执](#retire-split-billing)。

- 在[通知和补扫入口](../../labs/postgres-shipment-notify-batch/verify.py)改用[按票核对](../../labs/postgres-shipment-notify-batch/receipts.py)。按 ID 锁待办，缺失则登记，另起语句锁读回执。同号同量补完成标记，异量保留原件与差异，交给核查队列。只批准原回执正确的情形，修正前再比对当前值。无法读回则回滚。空批不等于争议已解决。
- 运行 `sh labs/postgres-shipment-notify-batch/verify.sh`，见[前提、接入与结果 SQL](../../labs/postgres-shipment-notify-batch/README.md#postgres-batch-review)、[断言](../../labs/postgres-shipment-notify-batch/verify_receipts.py)和[启动脚本](../../labs/postgres-shipment-notify-batch/verify.sh)。
- 2026-12-23 在 macOS arm64、PostgreSQL 17.12、Psycopg 3.3.2 上，原批次连续两次冲突，新流程能保留 201 的 2 对 9、复用 202、补入 203。并发确认只修正一次。另一票 204 仍待核查。实测本库回执、争锁与回滚，未验证真实审批、跨库或承运商接单。

<a id="retire-split-billing"></a>

## 计费在另一个库已入账，回执没回来还要重发吗？

**解决什么业务问题？** MySQL 已确认发送，看板也记了件数。独立计费库入账后未向源端登记回执，JetStream 的旧消息还可能被淘汰。盲目归档会失去核查依据，换号重发会多计。

**建议怎么使用？** 计费库把入账和原事件回执同事务写入。源仍保留待归档正文，按发货时的名单补查可信计费库，核对身份、原事件、票号和数量再镜像。在原回执查不到时继续保留或人工对账；真正未处理才考虑原号补发。两种下游本来同库时优先用[同库方案](#retire-all-projections)。

运行 `sh labs/nats-mysql-shipment-outbox/verify.sh --retire-split`。2026-12-21 在托管 Linux 用 MySQL 8.0.46、JetStream 2.15.3 和独立 SQLite 3.55.0 实测回滚、重投、Broker 淘汰后补查、错库与错件数拦截，归档再重投仍计 6 件。已归档但本地回执缺失时停止自动计费。[命令和接入](../../labs/nats-mysql-shipment-outbox/README.md#retire-split-billing) · [三组件验证代码](../../labs/nats-mysql-shipment-outbox/verify_retire_split.py)。未接生产计费、真实跨机服务身份或灾备恢复。

<a id="publisher-retry-schedule"></a>

## A 仓流不可用时让 B 仓继续发货入账

**推荐：MySQL 给失败票单独排重试时间，JetStream 负责发布和投递。** 把退避放进待发表，而不是让整个发送循环休眠或在网络调用期间持锁。用事件号、租约代数和发送者核对迟到失败；达到上限保留原件、挂起待处理。已使用 CDC 的项目应保留源位点和交付证据，不在同一链路另起一份独立发送计划。

接在发货交易后的发送器：短事务领票 → 原事件号发布 → 按代数确认或延迟 → 事务 Inbox 入账 → ACK。路由恢复后按当前代数解挂，再发原号原正文。先检查 A 仓 `sent=0` 且挂起、B 仓已独立入账，再检查解挂后两票各 12 件并复查重投。不要以 PubAck 代替实际入账。

运行 `bash labs/nats-mysql-shipment-outbox/verify.sh --retry-schedule`。2026-12-22 OpenAI 云端 Linux x86_64 联调 MySQL 8.0.46 和 JetStream 2.15.3，实际制造无匹配流、后建流恢复，并核对旧失败拒绝和两票入账；租期与退避用逻辑钟。见[运行与边界](../../labs/nats-mysql-shipment-outbox/README.md#发货发布失败后按票退避不挡住其他仓)、[重试字段](../../labs/nats-mysql-shipment-outbox/retry-schedule.sql)、[可运行验收](../../labs/nats-mysql-shipment-outbox/verify_retry_schedule.py)。未接实际仓、定时器、跨主机或线上集群。

<a id="camel-dedup-crash"></a>

## Camel 去重键存在，但业务历史一条都没有

**推荐：本库收件记录和业务历史同事务提交，成功后才完成业务消费。** Camel 路由独立 JDBC 仓库适合过滤重复，但若提前登记去重、进程在业务写入前退出，就可能漏账；不能只看仓库键。使用同事件号的业务唯一收件键和事务 Processor，重送时核对原内容；同号不同内容返回冲突。跨库或外部效果另需对账和补偿。

2026-12-22 真实 Camel 4.22.3 + H2 2.5.252：独立子 JVM 在去重登记后退出，重启直接重投仍留 0 历史；同库事务提交前退出时 0/0，提交后退出重放时 1/1，原 12 件不变。[接入、依赖和复现实验](../../labs/camel-jdbc-event-dedup/README.md#transactional-receipt-crash) · [运行入口](../../labs/camel-jdbc-event-dedup/verify-direct.sh) · [Processor 与强停测试](../../labs/camel-jdbc-event-dedup/src/test/java/io/github/middlewarelab/cameljdbcdedup/CrashRecoveryTest.java)。仅本库与 Direct 路由，未接真正 Broker 或 MySQL。

<a id="pg-receipt-statement-snapshot"></a>

## PostgreSQL 同号重发：为什么唯一键没插进去、同一条 SQL 又查不到回执？

在 READ COMMITTED 下，唯一键判断可以等到另一笔提交，但同一条 CTE 的读取仍用语句起始时的快照。将变更和重放核对拆成两条 SQL：先按店铺＋请求号尝试登记，无返回时用下一条查询找旧回执并核对包数。只有提交后才回复；同号异内容拒绝。这个结果只证明本地受理，不代表承运商接单。

[接入步骤和命令](../../labs/postgres-shipment-receipt-snapshot/README.md) · [三个真实连接的断言](../../labs/postgres-shipment-receipt-snapshot/verify.py)。首次提交后，旧写法空回执，新查询能取原 ID；首次回滚则由等待者写唯一回执。未发消息。

<a id="cdc-row-image"></a>

## CDC 没带运单号，是没变化还是被清空了？

发货状态从待交运变为已交运时，要把**当时**的运单号发给下游。能修改写入服务时优先同库 Outbox；只接 CDC 时，消费完整前后镜像并校验必需字段。缺字段不能当 NULL，更不能回查最新行去补历史。只需要维护当前状态时，才考虑基于可信旧值合并补丁。

[MySQL 8.0.46 的对照复现](../../labs/mysql-shipment-row-image/README.md) · [运行入口](../../labs/mysql-shipment-row-image/run.sh) · [实测记录](../../labs/mysql-shipment-row-image/verification.md)。`MINIMAL` 丢失不变运单号及旧状态，后续显式清空仍有 NULL；`FULL` 还原原事件的运单号，当前表已清空。未验 Canal、RocketMQ 或实际下游发布。

### Canal TCP 消费者怎样识别明确清空？

[MySQL → Canal 1.1.8 → Java TCP 客户端联调](../../labs/canal-shipment-row-image/README.md)：`RowData` 中找不到运单字段是缺列；找到 `Column` 且 `getIsNull()` 为真才是显式清空。MINIMAL 的状态更新不能构造历史快照；FULL 交运更新在当前表已清空时仍可取回原运单。见[客户端代码](../../labs/canal-shipment-row-image/InspectShipment.java)和[核对输出](../../labs/canal-shipment-row-image/verification.md)。本次只验证 TCP Protobuf，未验 RocketMQ 消息、持久入库或重投。

### 换成 RocketMQ，Java 还能区分缺列和 NULL 吗？

[真实 MySQL → Canal → RocketMQ 的两种消息模式对照](../../labs/canal-rocketmq-shipment-replay/README.md#shipment-mq-row-images)：`flatMessage=false` 从 Protobuf 检查列；`true` 从 `data[i]` 检查键并核对 `old[i]`，后者不是完整前镜像。无法确认旧状态、身份或当时的运单时不要补造历史通知。见[消费者验收](../../labs/canal-rocketmq-shipment-replay/ShipmentImages.java)与[源端写入脚本](../../labs/canal-rocketmq-shipment-replay/source_run.py)；本机 Broker 联调不代表阿里云 ONS 或业务入库已经验证。

<a id="redis-all-groups-ack"></a>

## 仓库已确认，计费没读，能删除这条发货消息吗？

不能拿一组的 ACK 当所有组的确认。Redis 8.2 用 `XACKDEL ... ACKED` 只在所有现有组读到并确认后删正文，且每组应在业务落库之后确认。提前登记必需组，不能拿它做历史补数或无限期保留。

[Redis 8.2.2 + SQLite 的接入步骤和实测](../../labs/redis-stream-multi-group-cleanup/README.md) · [两组账与重领断言](../../labs/redis-stream-multi-group-cleanup/verify.py)。直接 XDEL 后只有仓库 12 件；ACKED 则仓库和计费各 12 件，计费重领只认原回执。后来再建计费组已找不到删掉的正文。

<a id="warehouse-json"></a>
## 发货事件里出现两个运单号，为什么校验通过后下游仍可能拿错号？

**建议** 仓库出库服务若使用 shipmentId、trackingNo、warehouseCode 三字段契约，在交给发布接口前校验最终 JSON 文本。普通解析会保留最后一个同名值，校验通过后转发的原文却仍有两个值。若只有解析完的字典，必须把检查前移到第一次解析时。

1. 用 [publish_if_valid](../../labs/jsonschema-warehouse-event-compose/outbound.py) 接收原文和发布回调。Python 在构造字典前检查重复键，jsonschema 再按[组合契约](../../labs/jsonschema-warehouse-event-compose/warehouse-dispatched.schema.json)校验字段和仓码长度。合法文本原样交给回调。只需验证无歧义的内部对象时可复用[契约组合测试](../../labs/jsonschema-warehouse-event-compose/verify.py)。
2. 返回错误时隔离事件，记录事件标识和错误类型。凭已提交出库记录核实运单及仓号，再按业务更正流程生成新版本。不要任取第一个或最后一个值，不要反复投递原错报文。回调抛错时先查投递结果，按稳定事件 ID 重试并由下游判重。
3. 这个三字段契约不含件数或事件 ID，不能直接替换本页其他 Outbox 示例的消息体。它只检查单份原文，不能保证事务一致、重复投递只处理一次或仓号真实存在。入站扫码另看[扫码回执校验](shipment-scan-admission.md)。

2026-12-28，Python 3.13.7 与 jsonschema 4.26.0 实测。[原文测试](../../labs/jsonschema-warehouse-event-compose/verify_payload.py)两轮均拦截七份错误输入，合法原文保留 000423。见[命令与输出](../../labs/jsonschema-warehouse-event-compose/README.md#raw-json)。仅使用内存回调，未联调数据库或消息队列。

<a id="archive"></a>
## 发货待发事件归档后重传，如何避免再发一次？

单库一票一行且运单号不复用时，收到可信确认后在[同一事务中写回执、删待发行](../../labs/sqlite-returning-trigger-outbox/register.py)。重传查原始 SKU、包数和回执件数。若两种凭据同时存在或都找不到，暂停核对。不能仅凭事件消失就判定已投递。

[表结构](../../labs/sqlite-returning-trigger-outbox/verify.py) · [故障与竞争测试](../../labs/sqlite-returning-trigger-outbox/verify_replay.py) · [接入命令及证据](../../labs/sqlite-returning-trigger-outbox/README.md#archive)。2026-12-29，SQLite 3.50.4 实测重开后仍返回 12 件，未新增待发。仅测本地归档，外部确认由测试提供。
