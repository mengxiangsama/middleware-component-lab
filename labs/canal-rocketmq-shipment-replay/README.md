# Canal Protobuf → RocketMQ → 发货件数：一条变更带两行，重投不漏也不多算

## 解决什么业务问题？

一次写入两条发货 Outbox，分别是 3 件和 4 件。Canal 的一条变更记录可以携带两行，同一个 binlog 文件/位置不区分这两行。若按位置判重，会漏掉第二行；若按 Broker 消息 ID 判重，改成新消息重发会重复加。期望投递失败和重投后，两条明细一共只记 7 件。

## 建议怎么使用？

已有 Canal → RocketMQ 且使用 Protobuf 时，**逐条读取 `RowData`，以 Outbox 行的稳定 `event_id` 判重，登记事件与业务入账同事务，提交后才回消费成功。** 源端位点、Broker 消费组进度、业务已入账是三件事。只需要单库发货并允许轮询时，可选 [MySQL Outbox 轮询与发送确认](../nats-mysql-shipment-outbox/README.md) 的思路；已有 RocketMQ 不代表换成其它 Broker 的例程可以直接复用。按原生 binlog 做独立 CDC 时，见 [提交位点恢复例程](../mysql-binlog-shipment-outbox/README.md)，它不验证 Broker。

1. **发货服务 / 建表**：和业务写入同事务插入不可变的 Outbox，给每条事件自己的稳定 ID。若多个源不保证 ID 全局唯一，应把稳定来源标识也放进业务去重键。不能直接用订单号替代多条事件 ID。
2. **Canal / RocketMQ**：接入相同的库表、Topic 及实际消息格式。二进制试验对应官方 MQ 的非 raw-entry 序列化分支、`canal.mq.flatMessage=false`；不要把这套解析直接用到 flat JSON。分开检查源端事件是否进 Broker、目标消费组是否收到，以及目标数据库事务是否提交。
3. **Java 消费入口**：按 [Replay.java](Replay.java) 解外层 Canal 包，遍历 Entry 内的每条 RowData，取实际字段并验证表和事件类型。目标事务先按事件 ID 插入 Inbox，只有插入新行才增加发货件数；重投同 ID 同件数不加，同 ID 改件数则回滚并转异常核查，不静默放行。试验只支持不可变 Outbox 的 INSERT，不适用于拿唯一键覆盖可变行状态。
4. **确认与排查**：数据库提交前失败就不要报消费成功；提交后确认不确定，允许重投，按业务 ID 安全复用已提交结果。Broker 没消息时先对源端 Outbox、库表过滤、Canal 发布及位点；Broker 有消息则核对对应消费组、重试和目标事务。先只读核查，不用重置位点代替定位。坏数据的重试上限、死信和人工处置在生产接入另验。

## 运行与核对

从仓库根运行；非 root 的 Linux x86_64、JDK 21、Python 3、curl、unzip、sha256sum、sha512sum。为了不暴露 Broker 的额外监听端口，要求仅有 lo 的隔离网络环境；若隔离环境不能访问依赖源，可先准备已经核对的 RocketMQ 5.3.4 发行包及 [5 个已固定的 JAR](maven-artifacts.txt)，再通过 `LAB_ROCKETMQ_HOME`、`LAB_CANAL_REPLAY_DEPS` 指向绝对路径。脚本不修改这些预置产物，也不访问正式 Broker。临时命名服务、Broker、SQLite 数据和可选下载均隔离。

```sh
sh labs/canal-rocketmq-shipment-replay/verify.sh
```

**2026-12-09，托管 Debian Linux x86_64 / OpenJDK 21.0.13.1 / Canal 1.1.8 正式发布的序列化和反序列化类 / RocketMQ 5.3.4 Remoting / SQLite JDBC 3.51.2.0（库 3.51.2）。**

- 真实序列化器把同一 Entry 中的两行编码。构造时的批次 ID 为 41 与 99，在这条 MQ 非 raw-entry 分支下，两份载荷字节一致，反解批次 ID 均为 0；不是所有 Canal 模式都不传批次 ID。
- RocketMQ Broker 实际接收并重投，程序按重投计数断言。第一次在写入首行后回滚，独立连接读到 0 行 0 件；重投提交后故意再请求重试，独立连接读到 2 行 7 件；再重投、以新消息重新发布，各加 0。额外在本机直接调用同一个消费事务，先写新事件再碰到原事件改件数，整笔回滚后仍 2 行 7 件。
- **没有** 启动 Canal Server、真实 MySQL binlog、验证 Canal 源位点提交、RocketMQ 组位点持久化/重启、死信耗尽、云版 ONS 或外部发货。只能把结论用于该消费段的验证，不视为完整 CDC 联调；SQLite 正式事务并不证明 MySQL 下游兼容。

参考 [Canal MQ 配置](https://github.com/alibaba/canal/wiki/Canal-Kafka-RocketMQ-QuickStart)、[1.1.8 序列化源码](https://github.com/alibaba/canal/blob/canal-1.1.8/connector/core/src/main/java/com/alibaba/otter/canal/connector/core/util/CanalMessageSerializerUtil.java)、[消息 Entry 与 RowData](https://github.com/alibaba/canal/wiki/Developer-Guide-en)、[RocketMQ 进度](https://rocketmq.apache.org/docs/featureBehavior/09consumerprogress/)及[消费重试](https://rocketmq.apache.org/docs/featureBehavior/10consumerretrypolicy/)。

<a id="real-source"></a>

## 发货 Outbox 从真实 MySQL 到达 RocketMQ 后，怎么核对没有漏行？

**2026-12-09 04:00 维护轮新增源端验证。** 上面的重投例程用夹具模拟发布端；下面从真正的 MySQL 事务读 binlog，用 Canal Server 发布，最后才通过 RocketMQ 消费，把结果记进同一个 SQLite 下游。

```sh
sh labs/canal-rocketmq-shipment-replay/verify.sh --source
```

除上面的隔离环境外，需要 tar、dpkg-deb、Python 3.12 和 pip。复用已有的隔离 MySQL 启动器与官方 Canal deployer 1.1.8 发行包；可用环境变量 `LAB_CANAL_DEPLOYER_ARCHIVE` 提供该未解包的发行包，脚本校验 SHA-256 后解压到本轮专用目录。不会改动已有 Canal 或生产数据。

| 接入位置 | 本例配置及核对 |
| --- | --- |
| MySQL Outbox | InnoDB，`log_bin=ON`、`binlog_format=ROW`、`binlog_row_image=FULL`。从测试表建好后的实际文件/位置读增量；独立用户只读测试表并有复制所需权限。 |
| Canal Server | `canal.serverMode=rocketMQ`，`canal.mq.flatMessage=false`；限制为 `lab.shipment_outbox`，指定本机 RocketMQ NameServer、单 Topic、队列 0。先确认 MySQL 有 Binlog Dump 连接，再写测试数据。 |
| RocketMQ / 下游 | 新建消费组；按上面的逐行方式拆 `RowData`，稳定事件 ID 的 Inbox 与件数在同一事务。用后续一条 5 件的提交作为核对点，别仅用“暂时没收到 99”判断通过。 |

**本轮证据：** Debian Linux x86_64 / OpenJDK 21.0.13.1 / MySQL 8.0.46 / Canal Server 1.1.8 / RocketMQ 5.3.4 Remoting / SQLite JDBC 3.51.2.0、库 3.51.2。源库回滚的 99 件直到核对点均未进入下游；同一 INSERT 的 3 件与 4 件出现在一个真实 Entry 的两条 RowData，后一笔 5 件也入库。独立查询源库并从下游重新连库核对三个事件 ID，结果都是 3、4、5，共 12 件。同一文件单节点，只测增量起点后的 INSERT（不是历史全量导入）。

复制用户、旧认证兼容参数只用于回环夹具；生产按实际版本另验认证、TLS、权限和保留期。没有测试轮转、重启后源位点恢复、发布成功但 Canal 未确认、消费组位点重启、GTID、云 ONS 或外部副作用。上面重投实验与本轮源链路是两个不同的验收，不合并声称完整链路故障恢复已验证。

官方资料：[Canal RocketMQ 配置](https://github.com/alibaba/canal/wiki/Canal-Kafka-RocketMQ-QuickStart) · [MySQL 复制账号](https://dev.mysql.com/doc/refman/8.0/en/replication-howto-repuser.html) · [MySQL 提交与回滚](https://dev.mysql.com/doc/refman/8.0/en/commit.html)。

<a id="source-restart"></a>

## Canal 进程重启后，停机期间的发货事件怎么补齐？

**同一 MySQL 源、同一个 Canal destination、binlog 还在时，保留 Canal 的文件位点，让进程自己恢复。** 不要为了让进程先启动而清空位点、改成读日志末尾或重置 RocketMQ 消费组。先看 MySQL 的源文件和日志保留，再看 Canal 已保存的位点、RocketMQ 对应队列和消费组，最后用唯一事件 ID 核对业务是否入账。位点表明读到哪，不代表某笔业务已经成功；消费者仍然需要幂等和补对账。

本地最小复现沿用上面的 MySQL、Canal、RocketMQ、Java 和 SQLite 依赖。Canal 1.1.8 的 `file-instance` 把这一 destination 的游标写进 `${canal.file.data.dir}/example/meta.dat`，文件刷新周期可查 `canal.file.flush.period`。容器部署时，把实际数据目录挂到重建后仍可读写的持久卷，保持同一源与 destination；同一个状态目录不能给多个活跃 Canal 实例并发写。检查时只读，不手改位点文件。在 Kubernetes 上如果启动报目录不可读写，先核对 Java 进程的实际 UID/GID、卷挂载路径和读写模式，再按存储驱动支持情况检查 [卷权限与 fsGroup](https://kubernetes.io/docs/tasks/configure-pod-container/security-context/#configure-volume-permission-and-ownership-change-policy-for-pods)；有文件名或启动成功并不等于位点恢复通过。若源已切换或所需日志已清理，不按本例盲目续读，先对账，再确定恢复起点或补数据方案。

```sh
sh labs/canal-rocketmq-shipment-replay/verify.sh --source-restart
```

实际断点只针对 Canal 进程：源库与下游先对齐三笔共 12 件，等文件落下比初始化位置更靠后的游标后，结束该测试 JVM。MySQL 和 RocketMQ 不重启，Java 消费组与 SQLite 不变。此时提交一笔 6 件，源库进度前进而目标仍 12；用原始配置与原目录重新启动 Canal，再提交一笔 8 件作核对标记。测试分别检查实际 binlog 复制连接、游标文件、Broker 消费者收到的行和最终独立查询的业务数据，避免仅靠幂等后的总数把旧事件重发误判成没重发。

**实测：2026-12-09，托管 Debian Linux x86_64 / OpenJDK 21.0.13.1 / MySQL 8.0.46 ROW/FULL / Canal 1.1.8 / RocketMQ 5.3.4 Remoting / SQLite JDBC 3.51.2.0（库 3.51.2）。** 一次示例的初始化位点为 `binlog.000001:1725`；等 `meta.dat` 记录到最后一笔事务的提交位置 2312（事务后水位 2343），才向该测试 JVM 发 `SIGKILL`。停机期间提交 6 件，源水位到 2648，下游仍是 12。第二次启动产生了新的 MySQL Binlog Dump 连接，最终源和目标都是五个事件，共 26 件。到 8 件的核对标记为止，消费者原始行记录中五个 ID 各出现一次，回滚的 99 件未出现。位点数字会随测试实例改变，不是业务配置。

本例不能保证恰好一次。刷盘前的可观测重读见下一节；没有测写位点文件中途断电、位点过期或丢失（空目录另见[对照实验](#source-empty-meta)）、跨文件轮转、GTID/换源、MQ 已收但 Canal 尚未确认、Broker/消费端重启或云 ONS。独立的消费重投实验见本页开头；容器卷重建不在本轮验证范围。

参考官方 [Canal 1.1.8 file-instance 配置](https://github.com/alibaba/canal/blob/canal-1.1.8/deployer/src/main/resources/spring/file-instance.xml)和 [位点文件读写实现](https://github.com/alibaba/canal/blob/canal-1.1.8/meta/src/main/java/com/alibaba/otter/canal/meta/FileMixedMetaManager.java)。

<a id="source-unflushed"></a>

## 已收到的发货消息，Canal 重启后为什么又来一次？

**把重复投递当成正常恢复路径。** 重复也可以发生在消费端之外：本例是 Canal 恢复时重新读取了已经发布、但文件位点仍未覆盖的 MySQL 变更。不要用 RocketMQ 消息 ID 或队列偏移当业务去重键，重新发布会有新偏移。业务写入和消费记录继续在同一事务里按 Outbox 的稳定 `event_id` 判重；必要时把稳定来源也纳入唯一键。核对时把 MySQL binlog、Canal 文件位点、RocketMQ 队列与最终业务记录分开看。

在与上节相同的隔离依赖和配置上，从根目录运行：

```sh
sh labs/canal-rocketmq-shipment-replay/verify.sh --source-unflushed
```

1. 等源库三条明细共 12 件在下游入账，并观察文件位点已经覆盖该批。
2. 追加 7 件并确认下游已提交到 19 件，再核对 `meta.dat` 仍是旧游标；仅对夹具 Canal JVM 发 `SIGKILL`，MySQL、RocketMQ、消费组和 SQLite 原样保留。仅为扩大可观测窗口，此模式把 `canal.file.flush.period` 设成 30000 ms，不是生产建议。
3. 停机时源库再提交 6 件，恢复后写入 8 件作核对水位。检查同一条 7 件事件两次投递的源 binlog 位置一致、Broker 队列偏移不同且消费重试次数都是 0；第二次不新增这条明细。比对两端事件 ID 和件数，停机提交的 6 件也不能漏。

**2026-12-09 实测，版本及环境同上节。** 一次运行中，追加事件后 MySQL 水位到 2652，下游 4 行 19 件，Canal 文件却还在 `binlog.000001:2314`。重启前后同一 7 件行事件的源位置都是 `binlog.000001:2563`，它分别落在 RocketMQ 队列 0 的偏移 1 和 3，两次均是初次消费（重试计数 0）。原始记录中该 ID 出现 2 次，其余 5 个 ID 各 1 次；下游实际只有 6 个事件、总计 33 件，与源表一致，回滚的 99 件没出现。偏移和值只用于核对该次运行，不是配置项。

这个实验只确认**下游入账后文件游标仍旧**时可能发生源端重读；没有测到 Canal 内部 ACK 丢失时点，也不包含位点文件损坏、磁盘断电、跨文件轮转、Broker 重启或云 ONS。参见 [Canal 1.1.8 文件位点源码](https://github.com/alibaba/canal/blob/canal-1.1.8/meta/src/main/java/com/alibaba/otter/canal/meta/FileMixedMetaManager.java)、[Canal MQ 发布回调](https://github.com/alibaba/canal/blob/canal-1.1.8/server/src/main/java/com/alibaba/otter/canal/server/CanalMQStarter.java)和 [RocketMQ 消费重试](https://rocketmq.apache.org/docs/featureBehavior/10consumerretrypolicy/)。

<a id="source-routing"></a>

## 发货和库存更新怎么分发到不同的 RocketMQ Topic？

**在 Canal 实例中限定采集表，再按库表配置 `Topic:库.表`。** 例如发货事件给履约服务、库存变化给库存读模型，没配专用路由但确实要采集的记录发到默认 Topic。若这几个消费方并不需要不同的权限、处理资源或积压隔离，先保留一个 Topic，在消费者按消息体的 `database`、`table`、`type` 分流，配置更少。RocketMQ SQL92 不直接筛消息体里的 JSON 字段，见[消息体与用户属性实测](../rocketmq-sql92-body-vs-properties/README.md)。

1. **MySQL**：启用 ROW/FULL binlog，将待分发的业务记录随对应事务提交。本例有 `shipment_outbox`（发货）、`stock_change`（库存）、`route_audit`（审计）。`shipment_probe` 仅是验收表。
2. **Canal**：在全局 `canal.properties` 使用 `canal.serverMode=rocketMQ`、`canal.mq.flatMessage=true`，并配置真实可达的 RocketMQ NameServer（本例是回环环境的 `rocketmq.namesrv.addr`）。下面的配置写入对应 destination 的 `instance.properties`，不是写到消费端。
3. **RocketMQ 和 Java 消费端**：预建专用 Topic 和默认 Topic；各业务组订阅对应 Topic，校验消息里的库表、操作类型，再逐行读取 `data`。默认 Topic 也要可观测，收到非预期表先定位规则；它不会接收在采集层已经排除的表。接入实际业务时再把稳定事件 ID 判重与业务写入放到同一个目标事务，本节的 [Java 验收](FlatRoutes.java) 只读队列，不做业务入账。

```properties
canal.instance.filter.regex=lab[.](shipment_outbox|stock_change|route_audit|shipment_probe)
canal.mq.topic=lab_cdc_default
canal.mq.dynamicTopic=lab_cdc_shipping:lab.shipment_outbox,lab_cdc_stock:lab.stock_change,lab_cdc_shipping:lab.shipment_probe
canal.mq.partition=0
```

Canal 1.1.8 的实现先用完整库表名找第一条命中规则，没有才用库名找，再没有才发默认 Topic。同一层里，写在前面的宽规则会挡住后面的精确规则，精确写法本身不加优先级。比如把 `lab_cdc_stock:lab\\.shipment_out.*` 放在本例列表首位，会把发货送进库存 Topic；在 Java `.properties` 文件里双反斜杠才会留下一个给正则转义。不要颠倒冒号两侧；没有路由命中时，采集到的行仍可能出现在默认 Topic。

复用本页的真 MySQL、Canal、RocketMQ 和 JDK 环境：

```sh
sh labs/canal-rocketmq-shipment-replay/verify.sh --source-routing
sh labs/canal-rocketmq-shipment-replay/verify.sh --source-routing-broad
```

正常模式核对 `S-100=3` 只进发货、`I-100=4` 只进库存、`A-100=5` 只进默认 Topic。确认源表确实提交了排除行 `X-100=99`，另有发货行 `ROLLBACK-100=90` 已回滚；三个队列都读取到后置的独立提交标记，逐个核对标记前收到的全部业务 ID、表名和件数。对照模式把宽规则放到最前，预期发货 Topic 仅有标记，库存 Topic 同时有 3 件和 4 件，默认 Topic 仍是 5 件。实测三队列的标记偏移正常为 1/1/1，对照为 0/2/1（发货/库存/默认，偏移从 0 开始）。遇到缺消息，先按事件 ID 对照已提交源行、Canal 采集表和路由，再核查对应 Topic 里的原始队列与消费进度；不要先改位点。

**2026-12-09：** 托管 Debian Linux x86_64 / OpenJDK 21.0.13.1 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL Community 8.0.46 / Canal Server 1.1.8 / RocketMQ 5.3.4 Remoting。隔离单源、单 Broker，每个 Topic 一条队列，只验证增量 INSERT、flat JSON 和配置命中。没测跨 Topic 顺序或事务原子性、线上切换消费者、更新和删除、生产 ACL 或云 ONS。改路由不会自动搬走历史消息；上线时为旧 Topic 保留可核对的消费与补数计划。

参考 [Canal MQ 配置](https://github.com/alibaba/canal/wiki/Canal-Kafka-RocketMQ-QuickStart)、[Canal 1.1.8 实例配置](https://github.com/alibaba/canal/blob/canal-1.1.8/deployer/src/main/resources/example/instance.properties)及[路由实现](https://github.com/alibaba/canal/blob/canal-1.1.8/connector/core/src/main/java/com/alibaba/otter/canal/connector/core/producer/MQMessageUtils.java)。

<a id="source-empty-meta"></a>

## Canal 重建后能同步新发货，为什么停机期间的一笔漏了？

**新消息到达不等于停机积压已补齐。** 使用 Canal 1.1.8 的文件位点、非 GTID，且没有配置起始文件、位置或时间时，如果新数据目录没有旧游标，Canal 可能从 MySQL 当前 binlog 末尾开始。生产优先保留同一源、同一 destination 的可读写位点目录；先检查保存的文件/偏移和源日志是否仍保留，再处理恢复。日志出现 `prepare to find start position just show master status` 是排查线索，不能单靠日志断定到底少了哪些事件。RocketMQ 消费组回退不会造出 Canal 没发布的消息。

1. **部署/排查入口**：核对 `canal.file.data.dir` 的实际挂载、`<destination>/meta.dat`、进程 UID/GID 和配置的起始点。文件位点与 TSDB 中的表结构历史不是同一项状态。不要删除或手改原位点，也不要仅凭文件存在就判定可以安全续读。
2. **业务核对**：选取停机窗口内已提交的 Outbox 事件 ID，加一笔恢复后的核对事件。分别对比 MySQL 源表、RocketMQ 对应队列收到的 ID、目标 Inbox 和发货件数。本例的两个模式只在测试夹具去掉初始化起点；不要照搬到现网。
3. **已发现缺口**：保留现有位点和日志证据。旧位点可用时，评估同源重放并按稳定事件 ID 去重；旧位点无法确认或源日志已清理时，先圈定缺口，再从保留的业务 Outbox 或可信快照制定补数和回切水位，不盲目跳至最新位置。补数方案不是本例验证内容。

```sh
sh labs/canal-rocketmq-shipment-replay/verify.sh --source-retained-meta
sh labs/canal-rocketmq-shipment-replay/verify.sh --source-empty-meta
```

沿用同一组隔离依赖与配置。两次分别使用独立的 MySQL、RocketMQ 与下游夹具：先正常同步 3、4、5 共 12 件，等旧位点真正写入后结束 Canal，再提交停机期间的 6 件。两次重启都不配置起始点；一组保留原目录，另一组启动到新建空目录，且不删除原 `meta.dat`。确认新的 Binlog Dump 连接和启动分支后才提交 8 件核对标记。

| 仅重启 Canal | MySQL 源表 | RocketMQ 原始消费记录与 SQLite 实际入账 |
| --- | --- | --- |
| 保留原 `meta.dat` | 5 个 ID，26 件 | 未走“读取当前末尾”分支，两个新 ID 都收到，各一次；5 个 ID、26 件入账 |
| 新建空目录，无预设起点 | 5 个 ID，26 件 | 实际走“读取当前末尾”分支；收到重启后 8 件，停机时 6 件的 ID 缺失；下游 4 个 ID、20 件 |

**验证范围：** 2026-12-10，托管 Debian Linux x86_64、OpenJDK 21、MySQL 8.0.46 ROW/FULL、Canal Server 1.1.8、RocketMQ 5.3.4 Remoting、SQLite JDBC 3.51.2.0（库 3.51.2）。只验证同一源同一个 binlog 文件下的两种启动状态，未验证损坏文件、日志过期、GTID、TSDB 迁移、容器卷重建与云 ONS。参考 [Canal 1.1.8 的起点选择](https://github.com/alibaba/canal/blob/canal-1.1.8/parse/src/main/java/com/alibaba/otter/canal/parse/inbound/mysql/MysqlEventParser.java#L377-L474)及 [file-instance 配置](https://github.com/alibaba/canal/blob/canal-1.1.8/deployer/src/main/resources/spring/file-instance.xml)。

<a id="source-restore-meta"></a>

## Canal 误用空目录跳过积压，手里有旧位点，怎样补回漏掉的发货？

**同一 MySQL 源、同一 Canal destination、旧位点来自缺口之前且对应 binlog 仍完整可读时，停掉误配置的实例，将已核对的旧位点原样复制到新的恢复目录，再由一个 Canal 实例续读。** 保留原目录与误启动后生成的位点作为证据。不换 RocketMQ 消费组，不手工编造偏移。已入账事件也可能再次发布：先保证下游按不可变 Outbox 的稳定事件 ID 判重，再做重放。

1. **定位缺口**：对照停机窗口的 MySQL 已提交事件 ID、RocketMQ 队列消息与目标 Inbox。若队列里根本没有该 ID，回退消费组不会补出消息；若已有该 ID，先查消费侧，不先倒回 Canal。
2. **恢复前门槛**：确认源服务器身份、destination、配置和备份来历一致；用 `SHOW BINARY LOGS` 核查文件保留，并核实偏移及所需日志范围可读。该命令只列文件，单独不能证明备份偏移或源身份正确。先让错误实例退出，保留原备份和当前位点目录。使用有正确权限的隔离恢复目录；不要在运行中的目录覆盖文件。
3. **接入**：复用上述 MySQL、Canal、RocketMQ 和 Java 依赖与 Topic。在核对过的备份模式，保留 `<destination>/meta.dat` 并把 `canal.file.data.dir` 指到恢复目录。例程只覆盖非 GTID 的文件位点、同源同文件、固定表定义的 INSERT 型 Outbox，测试关闭 TSDB；生产若依赖历史表结构，不要把这次复制文件等同于恢复完整的 Canal/TSDB 状态。
4. **验收**：核对 Canal 选中的确是旧位点，跟踪一个新提交的结束标记。比较源与目标的**全部事件 ID 和件数**；已入账事件重放要增加 0 件，不能只看 Broker 接收量或总件数。缺少可信旧位点、源已变或文件已清理时，保留证据，改做停机窗口对账与业务 Outbox/可信快照补数；本例不验证那条补数路径。

```sh
sh labs/canal-rocketmq-shipment-replay/verify.sh --source-restore-meta
```

[源端切换脚本](source_run.py)和[消费校验](Replay.java)只对专用临时实例做切换。它保留同一个 RocketMQ Broker、消费组和 SQLite 文件：先入账 3 笔 12 件，停机提交 6 件；空位点目录启动后收到新提交的 8 件，目标只到 4 笔 20 件，源库已有 5 笔 26 件。停掉误配置的实例并复制保留的旧位点后，补入漏掉的 6 件；已经入账的 8 件从同一 binlog 坐标重新发布到另一个 Broker 偏移，第二次加 0 件；9 件标记入账后，两端都是 6 笔 35 件。

一次运行的旧位点为 `binlog.000001:2314`，空目录选择末尾 `2650`，恢复时重新选择 `2314`。两次 8 件投递均指向 `binlog.000001:2868`，RocketMQ 队列 0 偏移分别是 1 和 3，消费重试计数均为 0。坐标只是本次证据，不是通用配置。

**2026-12-12 验证边界**：托管 Debian 13 x86_64、JDK 21.0.13.1、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 ROW/FULL、Canal Server 1.1.8、RocketMQ 5.3.4 Remoting、SQLite JDBC 3.51.2.0。只切换回环 Canal 测试进程及数据目录；不包含损坏位点、文件缺失、GTID、换源、Kubernetes/PVC、生产 RDS、云版 ONS、真实发货，也不证明有状态更新的重放顺序安全。

参考 [Canal 1.1.8 位点文件读写](https://github.com/alibaba/canal/blob/canal-1.1.8/meta/src/main/java/com/alibaba/otter/canal/meta/FileMixedMetaManager.java)、[起点选择](https://github.com/alibaba/canal/blob/canal-1.1.8/parse/src/main/java/com/alibaba/otter/canal/parse/inbound/mysql/MysqlEventParser.java)、[MySQL SHOW BINARY LOGS](https://dev.mysql.com/doc/refman/8.0/en/show-binary-logs.html)与 [RocketMQ 消费进度](https://rocketmq.apache.org/docs/featureBehavior/09consumerprogress/)。

<a id="source-guarded-meta"></a>

## 旧位点备份疑似截断，怎样避免带错位点重启？

**在启动 Canal 前校验备份来源和内容。** 不要把打不开或校验不一致的 `meta.dat` 当成空目录继续启动，也不要用当前最新位点代替旧位点。旧位点是发货缺口的恢复起点；能收到新发货不代表积压补齐。

1. **备份时留清单。** 先让该实例停止写位点。把原始文件和已核对的恢复位置（文件名＋偏移）、destination、源 `SELECT @@GLOBAL.server_uuid`、`sha256sum meta.dat` 记入一份独立保留的清单。清单不能在恢复时从待验文件重新生成；若只剩来源不明的文件，不把校验成功当成已经证明跳过前的业务位置。
2. **恢复前拒绝异常。** 先比对 SHA-256，再解析这一版本的位点数据，检查目标 destination 和预期坐标。连接已核对的源，以只读的 `SELECT @@GLOBAL.server_uuid`、`SHOW BINARY LOGS` 核查身份和文件及长度；核实断点到当前的所需日志仍可读。日志列表不是事件边界证明，也不能排除检查后发生清理。拒绝时保留原目录与清单，不创建可供启动的位点，不改 RocketMQ 消费组。
3. **通过后才恢复。** 原样把已校验的字节写到隔离目录，采用[上一节的配置](#source-restore-meta)启动单实例。启动日志要确认选择了审核过的旧坐标；以源和目标事件 ID、件数及新结束标记验收。无可信备份、源变化或者日志已缺失时，改查业务 Outbox 或使用可对账的快照补数，不能靠这个脚本替代。

与[上一节](#source-restore-meta)相同的单源、非 GTID、真实组件和隔离环境。从仓库根，在已启用回环的仅回环 Linux 网络命名空间执行：

```sh
sh labs/canal-rocketmq-shipment-replay/verify.sh --source-guarded-meta
```

[脚本](source_run.py)在 Canal 已停、测试目标已有 4 笔 20 件时对照：文件缺失、截断导致摘要不符、刻意使用截断文件的摘要但 JSON 不合法、清单记录的源 UUID 与真实 MySQL 不同。这四种候选均不落恢复文件、不建立新复制连接、不增加入账。原文件通过校验后启动 Canal，从旧位置补入 6 件；重新收到已经入账的 8 件但不重记，末尾 9 件标记到达后，源与 SQLite 目标都是 **6 笔 35 件**。

一次实测在 `binlog.000001:2312` 保存备份；对照从 `2648` 接新消息，恢复仍从 `2312` 开始。重复的 8 件对应同一源坐标 `2866`、不同的 RocketMQ 队列偏移 1 和 3。坐标仅用于复核本次实验。

**验证范围（2026-12-13）**：OpenAI 托管 Debian 13 x86_64，JDK 21.0.13.1、CPython 3.12.16、MySQL 8.0.46 ROW/FULL、Canal 1.1.8、RocketMQ 5.3.4 Remoting、SQLite 3.51.2。拒绝来自示例的恢复门槛，不是 Canal 原生损坏处理。测试中源 UUID 不符来自错误的预期值，并没有真的换源。未测日志真实过期、检查到启动间的竞态、GTID、TSDB 恢复、PVC 迁移、云 ONS 或实际发货。

<a id="signup-coupon-retry"></a>

## 注册发券：一条真实 Flat JSON 的多行与重投

运行 `sh labs/canal-rocketmq-shipment-replay/verify.sh --source-signup-coupons`。同样要求隔离 Linux x86_64 仅有 loopback、非 root、JDK 21 和发行包下载；新模式另校验 Connector/J 8.4.0 并为独立 MySQL 导入测试 CA。Canal 配置使用 `canal.mq.flatMessage=true`、`canal.instance.filter.regex=lab[.]signup_member`、`canal.mq.topic=lab_signup_coupon`。发券库用户只授予券表 SELECT/INSERT，且不在 Canal 订阅范围。用 [Java 示例](SignupCoupons.java) 核对 ID、最终券表和 Broker 重投计数。

2026-12-13 托管 Debian 13.7 x86_64、JDK 21.0.13.1、MySQL 8.0.46 InnoDB、Canal 1.1.8、RocketMQ 5.3.4、Connector/J 8.4.0，本机临时网络和实例。一次 SQL INSERT 两行，同一条 Broker 消息的 `data` 中两个文本 ID 分别为 `9007199254740992`、`9007199254740993`；严格十进制解析后仍不同。第一张券已提交时注入失败并返回 `RECONSUME_LATER`；实际重投 `reconsumeTimes=1`，原第一人不重复、第二人补 1 张。故意用新消息再送同一内容新增 0。独立 MySQL 核对活动 7 只有两张，注册回滚的合成用户未发。

这是 RocketMQ OSS Java 客户端实际重投，不是关闭进程、丢成功 ACK 或生产补发；没有验证 Spring/Hutool、云 ONS、多活动、坏消息处置、来源迁移或规模。[业务场景](../../docs/scenarios/signup-coupon-cdc.md) · [Canal Developer Guide](https://github.com/alibaba/canal/wiki/Developer-Guide-en) · [RocketMQ 重试](https://rocketmq.apache.org/docs/featureBehavior/10consumerretrypolicy/)。

<a id="signup-coupon-invalid-row"></a>

### 合成坏包：第二行越界，第一行也不发

同一命令的附加验证（2026-12-13，与上表相同版本）。完成真实 Canal 和重投的成功链路之后，直接用 RocketMQ Producer 注入两行 Flat JSON：`9007199254740994` 合法且尚未发券，第二行 `9223372036854775808` 大于有符号 Long 上限。解析发生在发券之前；首次和 Broker 唯一一次重试都被拒绝，`reconsumeTimes` 分别是 0/1。通过独立观察者从实际 `%DLQ%` 队列读取，断言原始字节相同；独立 MySQL 仍是原来两张，合法第一行没有被部分发放。

仅为实验在一次性 Broker 创建可读的死信主题，不建议照搬到生产或向业务消费者开放死信。坏包不是 MySQL/Canal 输出；未验证云 ONS、Spring、告警、死信保留天数或人工修复后重放。[RocketMQ 重试与死信](https://rocketmq.apache.org/docs/featureBehavior/10consumerretrypolicy/) · [Java Long](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Long.html#parseLong(java.lang.String))。

<a id="shipment-mq-row-images"></a>

## RocketMQ 发货消息：没带运单不等于清空

**解决什么问题？** 订单交运后，下游要发出带原运单的历史通知。只改发货状态时，MINIMAL 可能省略运单；另一次修改明确置 NULL 才应清空当前投影。回查最新发货表，得到的也可能是后一次变更。

**怎么用？** 能改写入端时，优先使用[同库 Outbox](../../docs/scenarios/shipment-outbox-event.md)，一并保存交运当时的运单。只能读 CDC 且要重建交运事件时，让实际写入会话使用 ROW 与 FULL，并在 MQ 消费者里按消息模式验证字段；不要尝试用当前行、消息 ID 或固定默认值补缺失的历史数据。

- `canal.mq.flatMessage=false`：Java 从 `MessageExt.getBody()` 取字节，用 `CanalMessageDeserializer.deserializer` 解码，再遍历 Entry 和 RowData。检查约定字段是否出现，用 `Column.getIsNull()` 判断显式清空。
- `canal.mq.flatMessage=true`：解析 `data[i]` 的键是否出现，再判断其值是否为 JSON null；`old[i]` 是变更字段的旧值，不是完整原行。业务规则若要求旧状态，必须核实对应字段和源契约；不能把空的 `old` 当完整快照。
- 发货服务负责写入，Canal 获取已提交行变化，RocketMQ 传输，Java 消费者在业务入库前做转换和校验。适用时将发货单号＋修订＋事件类型写入幂等收件记录；缺关键字段先持久留证或阻住位点，不应作为处理成功。仅维护当前投影可从可信旧值有序合并补丁；历史通知不能靠新表回填。

### 复现

按本页真实源链路的依赖准备 OpenJDK 21、MySQL 8.0.46、Canal 1.1.8、RocketMQ 5.3.4；仅在非 root、只启用回环网卡的隔离 Linux 环境运行。有独立依赖目录时可使用脚本已有的 `LAB_*` 覆盖项。两种模式是互相独立的回环测试，使用相同输入：

```sh
sh labs/canal-rocketmq-shipment-replay/verify.sh --source-row-image-binary
sh labs/canal-rocketmq-shipment-replay/verify.sh --source-row-image-flat
```

源端对两张合成运单分别写三条修订，回滚第四条；由同 Topic 的标记确认队列读到末尾，再对照 MySQL 的最终值。消费者代码见 [ShipmentImages.java](ShipmentImages.java)。官方：[Canal MQ 配置与二进制解码](https://github.com/alibaba/canal/wiki/Canal-Kafka-RocketMQ-QuickStart) · [RocketMQ 5.3.4](https://rocketmq.apache.org/release-notes/2025/11/26/5.3.4/)。

### 核对结果与适用范围

- MINIMAL 交运修订 2：两种模式均没有运单字段。二进制在前镜像里仍给出主键 1；这个 Flat JSON 样本的 `data/old` 里都没有主键值。不能假设 `pkNames` 能找回行主键的值，更不能把修订号当运单主键。
- MINIMAL 修订 3：字段存在且值明确为 null。该消息说明源字段清空，但 Flat JSON 携带的信息不足以安全定位本例的目标行。
- FULL 交运修订 12：两种模式都能构造 `发货单 2 / 修订 12 / 原运单 881234`；此后的撤号修订 13 不重新发交运事件。实时表已到修订 14 且运单为空。Flat 的 `old` 仅含旧状态和旧修订，不含未变动的运单。
- 每种模式实际收到 6 条已提交 UPDATE 与 1 个标记，未收到回滚修订 5、15。2026-12-23 北京时间 23:00，OpenAI 托管 Linux x86_64，OpenJDK 21.0.13.1、MySQL 8.0.46、Canal 1.1.8、RocketMQ 5.3.4；真实单 Broker 单队列、本地 Java 拉取。从结束标记界定样本。未验证阿里云 ONS、消息重投、消费者位点提交、业务入库或跨分区顺序。

客户端输出节选（`before/old` 和 `after/data` 是两种模式的对应输出；`{}` 表示没有可用旧值）：

```text
Binary: Image rev=2 before/old={id=1} after/data={status_code=20, rev=2}
Flat:   Image rev=2 before/old={} after/data={status_code=20, rev=2}
Flat:   Image rev=3 before/old={} after/data={tracking_no=null, rev=3}
Flat:   Image rev=12 before/old={status_code=10, rev=11} after/data={id=2, status_code=20, tracking_no=881234, rev=12}
```
