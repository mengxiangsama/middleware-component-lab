# CDC、数据同步与流计算

数据库变更捕获（CDC）读取数据库日志中的已提交行变更。托管同步负责在数据源之间复制，流计算处理窗口和有状态的指标，集成管道负责连接多种来源与目标。下文给出组件的常见接入方式和检查项。

| 常见需求 | 组件 | 接入条件 |
| --- | --- | --- |
| 将 MySQL 数据持续复制到 MySQL 副本 | MySQL Replication | 同构实例，可维护一致的初始数据、binlog 保留及复制位点 |
| 将指定表同步到另一 PostgreSQL 数据库 | PostgreSQL Logical Replication | 发布端可开启逻辑 WAL，订阅端已建表，可维护复制槽和结构变更 |
| 从已有 MySQL 表提取变更，接入自有消费者 | Canal | 源库能保留 binlog，团队愿意维护位点、补数和消费端 |
| 捕获不同数据库的变更，由多个独立下游消费 | Debezium | 每种源库都有合适的连接器，需要持久化位点和可重放的下游通道 |
| 数据库搬迁或持续同步，由云服务管理任务 | 阿里云 DTS | 源端、目标端、地域和网络接入受支持，切流方案可核对 |
| 数据库全量加增量已进入 Flink 体系 | Flink CDC | 可维护 Flink 作业状态，所选连接器支持所需 DML 与 DDL |
| 对事件做窗口聚合、关联和有状态计算 | Apache Flink | 有可重放输入，确实需要事件时间或长期状态 |
| 在 Kafka 与外部系统之间运行标准连接器 | Apache Kafka Connect | 已有 Kafka，所需 source 或 sink 插件支持目标版本和数据格式 |
| 注册 Kafka 消息 Schema 并检查版本兼容 | Apicurio Registry | 生产端和消费端使用兼容的序列化格式与 Schema ID 编码 |
| 用统一管道对接多种数据源，做搬运和常见转换 | Apache SeaTunnel | 目标端连接器支持实际主键、更新、删除及恢复语义 |

## SQL 数据同步

以 MySQL `sync_orders(id, status, amount)` 表为例。使用 DTS 时选择表和全量加增量阶段。使用 Flink SQL 时，用 `mysql-cdc` 注册源表，注册支持更新和删除的目标表，通过 `INSERT INTO ... SELECT ...` 提交同步任务。两种方式都要核对表名、字段类型和主键映射，检查目标实际支持的写入模式。 [DTS 同步场景](https://www.alibabacloud.com/help/zh/dts/user-guide/data-synchronization-scenarios) · [Flink CDC MySQL 数据源](https://nightlies.apache.org/flink/flink-cdc-docs-stable/docs/connectors/flink-sources/mysql-cdc/) · [Flink 连接器保证](https://nightlies.apache.org/flink/flink-docs-stable/docs/connectors/table/overview/)

1. 首次全量读取存量行，记录快照对应的增量起始位点。后续 CDC 读取日志中的新增、修改和删除。以目标实际生效的主键应用对应的插入、更新或 upsert、删除。目标若只支持追加，输出是变更记录流，旧版本和删除需通过变更类型表达。
2. 用同一测试范围做一次新增、修改和删除。例如新增 `1001`，更新已有记录 `1002` 的 `status`，删除已有记录 `1003`。观察任务追过这批提交的水位，避免在核对期间继续修改这段样本。
3. 在两端执行相同范围的查询（表名经过映射时替换为对应目标表）。除行数外，对照每个键、更新字段和删除结果。此例应看到 `1001`、更新后的 `1002`，以及 `1003` 已不存在。同样的总数可能掩盖一增一漏，也可能掩盖旧值。

```sql
SELECT COUNT(*) AS row_count
FROM sync_orders
WHERE id BETWEEN 1001 AND 1003;

SELECT id, status, amount
FROM sync_orders
WHERE id BETWEEN 1001 AND 1003
ORDER BY id;
```

数据同步推进表中记录。若还要同步源端 DDL，核对链路对加列、精度变更、重命名和删列的处理。部署环境里的 SQL 变更脚本可用 Flyway 或 Liquibase 做版本管理。 [数据库变更工具](release-tools.md#flyway)

## MySQL Replication

- MySQL 原生复制通过源实例的 binlog 向 MySQL 副本传输变更。可以用 binlog 文件和位置，也可以用 GTID 自动定位。默认异步，源端提交时副本可能尚未接收或应用，读副本可能看到旧值。 [MySQL 复制概述](https://docs.oracle.com/cd/E17952_01/mysql-8.4-en/replication.html) · [GTID 自动定位](https://docs.oracle.com/cd/E17952_01/mysql-8.4-en/replication-gtids-auto-positioning.html)
- **常用用法**。以带存量数据的 GTID 复制为例，确认源和副本的 `server_id` 唯一，源启用 binlog，按版本启用 GTID 并准备复制账户。在副本恢复与 GTID 集合匹配的一致性备份。通过 `CHANGE REPLICATION SOURCE TO` 设置来源和 `SOURCE_AUTO_POSITION = 1`，再执行 `START REPLICA`。采用文件位点时，从一致性快照记录的文件和位置开始。 [GTID 初始化与备份](https://docs.oracle.com/cd/E17952_01/mysql-8.4-en/replication-gtids-failover.html) · [开始 GTID 复制](https://docs.oracle.com/cd/E17952_01/mysql-8.4-en/replication-gtids-howto.html)
- 在副本执行 `SHOW REPLICA STATUS`，查看 `Replica_IO_Running`、`Replica_SQL_Running`、`Last_IO_Error` 和 `Last_SQL_Error`。GTID 模式可以在测试变更提交后记录源端 `@@GLOBAL.gtid_executed`，在副本带超时调用 `WAIT_FOR_EXECUTED_GTID_SET`，返回 `0` 后用上述 SQL 核对记录。`Seconds_Behind_Source` 为 `0` 也可能存在接收端落后。再暂停并恢复测试副本，验证从原位点追平。源日志已清理时，按手册重新准备一致性基线。 [复制状态](https://docs.oracle.com/cd/E17952_01/mysql-8.4-en/show-replica-status.html) · [GTID 等待函数](https://docs.oracle.com/cd/E17952_01/mysql-8.4-en/gtid-functions.html) · [GTID 恢复边界](https://docs.oracle.com/cd/E17952_01/mysql-8.4-en/replication-gtids-auto-positioning.html)

- [真实业务场景：改址后读副本](../scenarios/shipment-address-snapshot.md#replica-revision-floor)。验证日志收到与执行不同，且 GTID 等待成功后仍要换新的读视图。

## PostgreSQL Logical Replication

- **常用用法**。发布库用 publication 选择复制的表，订阅库用 subscription 接收数据。发布端设置 `wal_level=logical` 并预留 WAL sender 和复制槽，订阅端预留逻辑复制 worker。复制账号需要连接和复制权限，首次复制需要源表的 `SELECT` 权限。目标库先建同名且兼容的表。默认复制初始存量，再追增量。下面的连接值按测试环境填写，认证信息从所在环境安全提供。 [快速设置](https://www.postgresql.org/docs/current/logical-replication-quick-setup.html) · [复制参数](https://www.postgresql.org/docs/current/logical-replication-config.html) · [账号权限](https://www.postgresql.org/docs/current/logical-replication-security.html)

```sql
-- 两端均执行
CREATE TABLE public.repl_orders (id bigint PRIMARY KEY, status text NOT NULL);

-- 发布库执行，保留一条存量数据验证初始复制
INSERT INTO public.repl_orders VALUES (1001, 'pending');
CREATE PUBLICATION lab_orders_pub FOR TABLE public.repl_orders;

-- 订阅库执行，将连接参数替换为测试发布库
CREATE SUBSCRIPTION lab_orders_sub
  CONNECTION 'host=publisher.example.com dbname=lab user=replicator'
  PUBLICATION lab_orders_pub;
```

- **复制边界**。发布 `UPDATE` 和 `DELETE` 时，通常用主键作为 replica identity。无主键时可指定满足条件的唯一索引，或在验证定位成本后用 `REPLICA IDENTITY FULL`。DDL 和序列值需分别处理。增列时可先更新订阅端再更新发布端，切到目标端写入前检查序列位置。消费者停滞时复制槽会保留 WAL，需关注源库磁盘和 `pg_replication_slots.restart_lsn`。若达到 `max_slot_wal_keep_size` 后所需 WAL 已被清理，应核对水位并重新建立一致性基线。 [发布与 replica identity](https://www.postgresql.org/docs/current/logical-replication-publication.html) · [复制限制](https://www.postgresql.org/docs/current/logical-replication-restrictions.html) · [WAL 保留参数](https://www.postgresql.org/docs/current/runtime-config-replication.html)
- **验证**。先在订阅端读到 `1001`，然后在发布端新增 `1002`、更新 `1001`，确认目标追平后再删除 `1002`。用同一主键范围核对结果。暂停订阅后再提交一条变更，观察发布端 slot 保留和订阅端 `pg_stat_subscription`，恢复后检查变更追平。 [监控](https://www.postgresql.org/docs/current/logical-replication-monitoring.html) · [订阅管理](https://www.postgresql.org/docs/current/sql-altersubscription.html)

[运行 PostgreSQL 订单表逻辑复制实验](../../labs/postgres-logical-replication/README.md)。两实例通过真实复制协议传输数据，测试读取订阅端的具体行，并核对暂停、恢复及撤掉订阅前后的复制槽。

[MySQL 发货 Outbox 的 binlog 续读](../../labs/mysql-binlog-shipment-outbox/README.md)使用独立复制客户端和 SQLite；实测仅推进源提交后的位点，并与下游写入一起提交；[同源轮转](../../labs/mysql-binlog-shipment-outbox/README.md#rotation)时也写完整文件名和偏移。它不是 Canal、Debezium 或实际消息渠道联调。

## Canal
注册发券：如果 Flat JSON 一条消息带多行，Java 必须遍历全部行；按活动＋会员防重，整条重投补缺不多发。见[业务方案](../scenarios/signup-coupon-cdc.md)和[真实回环联调](../../labs/canal-rocketmq-shipment-replay/README.md#signup-coupon-retry)。

- **常用用法**。启用 MySQL binlog 并核查所选版本要求的日志格式、权限和保留期。创建订阅实例并限定库表。直连客户端执行 `subscribe`、`getWithoutAck`，读取变更类型和行数据，目标落地后 `ack`，处理失败时 `rollback`。对测试表做一次新增、修改和删除，核对三类事件。 [Canal Client API](https://github.com/alibaba/canal/wiki/ClientAPI)
- 适合自管 MySQL binlog 订阅以及已有 Canal 消费方的系统。需要历史数据时，准备与起始位点对齐的全量基线，可使用独立回填或所选适配器的导入能力。核查主从切换之后仍能解释当前文件位置或 GTID。 [Canal 工作原理](https://github.com/alibaba/canal/wiki/Introduction)
- MQ 二进制模式遍历同一 Entry 的多个 RowData。按业务事件 ID 判重，不按批次 ID 或 binlog 文件/位置直接去重。见 [Canal Protobuf → RocketMQ → SQLite 消费段](../../labs/canal-rocketmq-shipment-replay/README.md)；默认模式只验消费段；[真实源链路](../../labs/canal-rocketmq-shipment-replay/README.md#real-source)用单个 MySQL binlog 验证 Canal Server 实际发布，不等于位点恢复。只有 Canal 停机且源日志仍在时，见 [文件位点续读](../../labs/canal-rocketmq-shipment-replay/README.md#source-restart)；与 RocketMQ 消费组位点分开核查。已入账但文件位点仍旧时，见 [真实源端重发](../../labs/canal-rocketmq-shipment-replay/README.md#source-unflushed)，不要按新消息偏移重复入账。
- **重启后只收到新消息**：在同源且没有配置起点的非 GTID 文件模式，对比[保留位点与新建空目录](../../labs/canal-rocketmq-shipment-replay/README.md#source-empty-meta)，核对停机窗口的具体事件 ID，不用启动成功代替对账。若确认是空目录跳过积压且有同源同文件的可信旧备份，见[恢复旧位点并去重](../../labs/canal-rocketmq-shipment-replay/README.md#source-restore-meta)。备份缺失、摘要不符或源身份不符时，用[恢复前门槛](../../labs/canal-rocketmq-shipment-replay/README.md#source-guarded-meta)拒绝启动，不改最新位点。
- **发货和库存分 Topic**：在 Canal 采集过滤之外，用 `Topic:库.表` 配动态路由。未命中路由但已采集的变更去默认 Topic；宽规则写太靠前可能抢先命中。见 [MySQL → Canal → RocketMQ Flat JSON 路由联调](../../labs/canal-rocketmq-shipment-replay/README.md#source-routing)。
- 直连客户端在目标变更持久化后按顺序确认批次。目标已提交但确认未成功时可能重读，按来源事件标识或业务版本消除重放影响。并行处理时，按实体维持顺序，批次确认也不能越过未完成的批次。 [Canal Client API](https://github.com/alibaba/canal/wiki/ClientAPI)
- 在目标提交之后、批次确认之前中断客户端。恢复后核对目标内容，再演练源日志过期后的重建路径。

## 阿里云 DTS

- 此处的 DTS 指阿里云 Data Transmission Service。搬库选择迁移，长期复制选择同步，向应用提供增量变更选择订阅。评估具体链路支持的数据源、地域、网络接入、权限、主键限制、数据类型映射、DDL 和服务成本。 [DTS 产品概述](https://www.alibabacloud.com/help/zh/dts/product-overview/what-is-dts)
- **常用用法**。以单向同步为例，在控制台创建任务，填写源库和目标库，选择库表和需要的结构、全量、增量阶段，预检查通过后启动。等待增量追平，在源表做一次增删改，再对照目标表、任务延迟和校验结果。 [DTS 同步场景](https://www.alibabacloud.com/help/zh/dts/user-guide/data-synchronization-scenarios)
- 同步可按链路选择结构、全量和增量阶段。已有目标基线时，先把基线与源端增量位点对齐。双向同步另需确认写入归属、冲突处理和重置行为。迁移验收定义停止旧端写入的时机、追平水位及源目标对账条件。 [DTS 同步场景](https://www.alibabacloud.com/help/zh/dts/user-guide/data-synchronization-scenarios)
- 用带写入负载的测试库演练全量转增量、任务暂停追平和不兼容 DDL。按同一水位比较行数、关键字段、删除与业务汇总，记录切换耗时以及如何恢复旧端写入。

## Apache Flink

- 适合事件时间窗口、跨流关联和有状态计算。定义业务键、水位线、迟到数据处理、状态保留、热点键和背压处置。简单的逐行映射可先评估集成管道，以减少集群和状态维护成本。 [Flink 有状态流处理](https://nightlies.apache.org/flink/flink-docs-stable/docs/concepts/stateful-stream-processing/)
- **常用用法**。在 SQL Client 中用 `CREATE TABLE` 注册源和 sink，按需要设置事件时间与 `WATERMARK`，以 `INSERT INTO ... SELECT ...` 提交计算。先用时间和结果已知的样本验证窗口，再投递一条乱序样本观察输出。Java 作业也可以用 DataStream API。 [Flink SQL 快速入门](https://nightlies.apache.org/flink/flink-docs-stable/docs/getting-started/quickstart-sql/)
- 作业从持久化 checkpoint 恢复状态并重放源数据。单个目标的端到端保证依赖可回放的源、能完成并恢复提交的事务 sink，或具备严格幂等语义的写入。以主键覆盖相同记录只能保护满足该条件的结果，读者仍可能在重放时观察到旧值。逐个核实连接器、写入模式和版本。 [Flink 连接器容错保证](https://nightlies.apache.org/flink/flink-docs-stable/docs/connectors/table/overview/)
- 在 checkpoint 前后分别终止作业，核对窗口、迟到事件和目标输出。用真实连接器测试待提交事务恢复，检查目标暂不可用时是否可以在日志保留期内追平。

- **事件时间窗口**。在 [订单付款样本实验](../../labs/flink-event-time/README.md) 中，用付款时间和门店构建 10 秒滚动窗口。观察乱序但仍能入窗的事件，再推进 watermark，让已经超过迟到边界的事件进入 side output。测试分别核对两个窗口的金额和迟到记录。

## Flink CDC

- 适合在 Flink 作业或 CDC Pipeline 中读取库表快照及后续行变更。以 MySQL 增量快照为例，按分片做快照并记录进度，随后衔接 binlog。评估分片列、源库读负载、连接器与 Flink 兼容性，以及日志能否覆盖回填和恢复窗口。 [Flink CDC MySQL 数据源](https://nightlies.apache.org/flink/flink-cdc-docs-stable/docs/connectors/flink-sources/mysql-cdc/)
- **常用用法**。在 Pipeline YAML 中指定 `source`、`sink` 和选用的启动方式，准备源表与目标连接器，启用 checkpoint 后提交作业。用源端已有样本验证快照，再新增、修改、删除一行，核对目标收敛。使用 Flink SQL 时可注册 `mysql-cdc` 表观察变更结果。 [Flink CDC Pipeline 快速入门](https://nightlies.apache.org/flink/flink-cdc-docs-stable/docs/get-started/quickstart-for-1.20/cdc-up-quickstart-guide/)
- Pipeline 对源 DDL 的处理取决于 schema 演进策略和 sink 能力。先核查加列、改类型、重命名、删列等操作的支持、失败处理和数据转换。源端 checkpoint 恢复语义和目标端落地语义需分别验证。 [Flink CDC Schema 演进](https://nightlies.apache.org/flink/flink-cdc-docs-stable/docs/core-concept/schema-evolution/)
- 在快照分片读到一半时更新和删除同一主键，并在全量转增量附近重启，检查旧快照不会覆盖新值或使删除的行重新出现。再通过实际连接器验证一次允许的 DDL 和一次不支持的 DDL。

## Apache Kafka Connect

- Connect worker 运行并分配连接器的任务。Source connector 把外部数据写入 Kafka，sink connector 读 Kafka 并写外部目标。Debezium 的 MySQL 连接器是运行在 Connect 上的 source 插件，读取 binlog 并产出变更记录。学习时可用单 worker，多个 worker 的 distributed 模式通过 Kafka 内部主题持久化配置、源位点和任务状态，并支持任务重新分配。 [Kafka Connect 用户指南](https://kafka.apache.org/44/kafka-connect/user-guide/) · [Debezium MySQL 连接器](https://debezium.io/documentation/reference/stable/connectors/mysql.html)
- **常用用法**。给 worker 安装兼容插件，用 `GET /connector-plugins` 检查所在 worker 的插件。配置 `connector.class`、转换器以及插件所需的源或目标参数，sink 指定 `topics` 或 `topics.regex`。用包含 `name` 和 `config` 的 JSON 调用 `POST /connectors`，再通过 `GET /connectors/{name}/status` 同时检查 connector 和各 task 的状态。单 worker 可用 FileStream source 和 sink 把一行文本经测试 topic 送到目标文件。 [Kafka Connect REST API 与示例](https://kafka.apache.org/44/kafka-connect/user-guide/)
- 支持位点管理接口的版本可用 `GET /connectors/{name}/offsets` 查看位点。Source 位点由插件定义，sink 使用 Kafka 消费位点。调整或重置位点前先停任务，并核对回放范围和外部目标已有数据。按错误阶段配置重试和容忍策略，在支持的 sink 错误路径配置 DLQ。跳过坏记录会使主目标缺少该记录，需核对 DLQ 及处理结果。Exactly-once 依赖连接器和 worker 配置，source 需要支持此机制的 distributed worker，sink 还需验证外部写入与恢复。 [Kafka Connect 位点、错误及交付语义](https://kafka.apache.org/44/kafka-connect/user-guide/)
- 写入可识别的记录后重启 worker，记录任务迁移与恢复前后的位点和目标内容。再投递一条无法转换的测试记录，观察任务停止或记录进入 DLQ 是否符合配置。在 sink 已落地、消费位点尚未提交时中断任务，核对恢复后是否产生额外写入。

### 搭配 Kafka 传输文件并按位点续跑

将 FileStream 插件接入 standalone Worker，使用 Source 从追加文件逐行读取，用 [Kafka](messaging.md#apache-kafka) Topic 传递，再由 Sink 追加到目标文件。Worker 本地保存 Source 的文件位置，Kafka 保存 Sink 的消费组位点。运行 [FileStream 发货记录实验](../../labs/kafka-connect-filestream/README.md)，观察 Worker 重启前后的两端位点及输出。[Kafka Connect 4.4 用户指南](https://kafka.apache.org/44/kafka-connect/user-guide/)

## Redpanda Connect

发货事件流可以用 Bloblang 映射出下游字段，通过 `catch` 保留坏消息的原文和错误原因，再用 `switch` 将两类结果写到不同输出。运行 [Redpanda Connect 发货事件](../../labs/redpanda-connect-shipment-quarantine/README.md)，检查消息经过实跑管道后写入的两个文件。 [Redpanda Connect catch](https://docs.redpanda.com/connect/components/processors/catch/)

## Python JSON Patch

[仓区配置候选副本](../../labs/jsonpatch-warehouse-atomic-candidate/README.md)对照就地补丁报错后半修改与候选整体通过才生效。

## Jayway JsonPath

[发货运费按行核对](../../labs/jsonpath-shipment-fee-alignment/README.md)实测通配结果跳过缺字段，可按完整行保留运单号和缺失状态。

## JSONata

承运商回调接收层可以用 JSONata 将不同字段、状态码与时间格式统一成发货事件。用本地映射文件处理各来源，再让 Node.js 调用同一转换入口。运行 [JSONata 承运商状态回调](../../labs/jsonata-carrier-webhook/README.md)，核对两个输入格式生成同一 JSON，以及无效输入的报错。 [JSONata Node.js 集成](https://docs.jsonata.org/using-nodejs)

## Java JAXP

承运商用 XML 交接发货数据时，先用本地可信 XSD 验证整份清单，再取业务明细。运行 [JAXP + XSD 清单验证](../../labs/jaxp-carrier-manifest-schema/README.md)，核对协议命名空间、同份清单内唯一的运单号，以及非负整数分。

## NetworkNT JSON Schema

订单事件在发往队列前，可用同一份 Draft 2020-12 Schema 检查实际 JSON。用 `if` 与 `then` 按配送方式要求地址，在顶层和地址对象上分别限制额外字段。运行 [NetworkNT + JSON Schema 订单事件实验](../../labs/json-schema-order-validation/README.md)，核对合法订单的发布回调和非法字段的错误位置。[NetworkNT Validator](https://github.com/networknt/json-schema-validator)

## Python jsonschema

[扫码回执入列前](../scenarios/shipment-scan-admission.md)先查重复字段和运单号尾换行。坏消息堵住扫码报表时看[消费端隔离](../scenarios/shipment-scan-admission.md#scan-quarantine)。报表多计先查[扫码重发与消费重投](../scenarios/shipment-scan-admission.md#scan-relay)。重传时再按[来源和扫码事件号](../scenarios/shipment-scan-admission.md#scan-replay)去重。需要合法时区时，参考[启用时间格式验证与启动自检](../../labs/jsonschema-shipment-timestamp/README.md)，核对有无可选依赖时的实际行为。

多个仓库事件复用发货规则时，在最终契约收紧未知字段，避免把合法扩展一并拒绝。查看[仓库发货契约组合](../../labs/jsonschema-warehouse-event-compose/README.md)中的反例、拒绝条件和发布门禁。遇到[同一份出库事件里出现两个运单号](../scenarios/shipment-outbox-event.md#warehouse-json)时，在解析阶段判重。

## Pydantic

### 区分未提供与显式更新

部分修改不能把字段默认值落库，也不能吞掉显式关闭和清空。[实测：运单 PATCH 的三种输入](../../labs/pydantic-shipment-field-patch/README.md)。 [运单修改时先拒绝重名字段](../scenarios/shipment-header-pagination.md#patch-keys)。

迁移外部字段名时应定义双写冲突规则，避免优先级掩盖两个业务 ID。[承运商运单字段迁移](../../labs/pydantic-shipment-alias-migration/README.md)对照旧名、新名和冲突拒绝。[回执接收场景](../scenarios/shipment-scan-admission.md#carrier-alias)先查同名覆盖。

## xxHash

对完整字节流累计状态后再计算一次非加密指纹，避免将读取分块误当成业务边界。运行 [xxHash 流式运单](../../labs/xxhash-shipment-stream/README.md)，核对不同分块与真正的金额变化。

## fxamacker/cbor

库存快照在不同服务间使用 CBOR 时，可以先严格解码，再按确定性选项重新编码并计算内容摘要。运行 [Go CBOR 库存指纹](../../labs/cbor-stock-fingerprint/README.md)，核对输入字段重排后的一致性、内容改变后的区别及无效字节的拒绝。 [RFC 8949 确定性编码](https://www.rfc-editor.org/rfc/rfc8949.html#section-4.2.1)

## Apache Avro

发货金额事件在 Java 生产者与消费者之间传递时，可共享包含 `decimal` 逻辑类型的 Schema，并在两边注册 `DecimalConversion`。运行 [Avro 发货金额](../../labs/avro-shipment-fee-decimal/README.md)，核对正费用、冲减、零值往返，以及超出约定精度时的异常。[Avro 精确小数](https://avro.apache.org/docs/1.12.0/specification/#decimal) [对账金额变十倍](../scenarios/shipment-reconciliation-freshness.md#fee-decimal)时检查两端小数位。

**状态枚举演进**：运行 [Avro 发货状态回退](../../labs/avro-shipment-status-enum/README.md)，核对未知符号、reader 枚举默认值和发货通知分支。

### 分步迁移运单字段名

先更新 reader 兼容旧新 writer，再切生产者；旧 reader 不会因新 writer 设置别名自动兼容。运行 [Avro 运单字段别名](../../labs/avro-shipment-field-rename/README.md)，核对旧读新、新读旧、桥接 reader 和空默认值是否保留真实 ID。

## Apicurio Registry

- **常用用法**。集中登记 Avro、JSON Schema 或 Protobuf 等消息 Schema。用 `groupId` 归类、用 `artifactId` 标识 Schema，按 version 管理演进。每个版本有独立的 `globalId`，内容相同的多个版本可共享 `contentId`。在控制台创建一项 Avro artifact 并上传首版，例如 `lab/orders-value` 的版本 `1`，Schema 可使用含 `id: long` 和 `status: string` 的 `OrderStatus` record。 [核心概念](https://www.apicur.io/registry/docs/apicurio-registry/3.3.x/getting-started/assembly-registry-concepts-glossary.html) · [控制台注册](https://www.apicur.io/registry/docs/apicurio-registry/3.3.x/getting-started/assembly-managing-registry-artifacts-ui.html)
- **Kafka 接入**。以 3.3 系列的 Avro Java SerDes 为例，生产端配置 `AvroKafkaSerializer`，消费端配置 `AvroKafkaDeserializer`，两端指向同一 Registry API（`apicurio.registry.url`，例如 `https://registry.example.com/apis/registry/v3`）。生产端通过 `apicurio.registry.artifact.group-id`、`apicurio.registry.artifact.artifact-id`、`apicurio.registry.artifact.version` 选择预注册版本。序列化器把 Schema ID 写入消息载荷前缀，或按配置写入 header。反序列化器据该 ID 查到写入 Schema。两端需匹配 ID 类型、存放位置和编码长度。3.3 默认用 4 字节 `contentId`，升级旧客户端前验证历史消息回放。 [Kafka SerDes 配置](https://www.apicur.io/registry/docs/apicurio-registry/3.3.x/getting-started/assembly-configuring-kafka-client-serdes.html) · [2.x 到 3.x 的 ID 编码变更](https://www.apicur.io/registry/docs/apicurio-registry/3.1.x/getting-started/assembly-migrating-registry-v2-v3.html)
- **兼容规则和验证**。在 artifact 上启用 `COMPATIBILITY`，例如 `BACKWARD_TRANSITIVE` 要求新 Schema 能读取所有旧版本写入的数据。相同规则按 artifact、group、全局的顺序生效。在版本 2 加一个默认值为 `null` 的 Avro 可选字段，验证能注册且新消费者能回放旧消息。再尝试把 `status` 从字符串改为整数，检查上传被拒绝且原版本仍可读取。用未缓存 Schema 的消费者模拟 Registry 不可用，核对查找失败、重试与恢复。 [规则与优先级](https://www.apicur.io/registry/docs/apicurio-registry/3.3.x/getting-started/assembly-intro-to-registry-rules.html) · [兼容模式](https://www.apicur.io/registry/docs/apicurio-registry/3.3.x/getting-started/assembly-rule-reference.html)

运行 [Apicurio Registry + Apache Avro](../../labs/apicurio-avro-compatibility/README.md)，在真实 Registry 上设置 artifact 级 `BACKWARD`。对照带默认值的新字段和无默认值的必填字段，再查已注册版本。

## Debezium

[发货落库后发布事件](../scenarios/shipment-outbox-event.md)比较本地 Outbox、CDC 及事务消息，分别说明被验证的提交和交付边界。

- 适合将数据库行级变更分发给多个下游。以 MySQL 连接器经 Kafka Connect 写 Kafka 为例，初始快照建立基线，随后从对应 binlog 位点读取增量。保留 Connect 位点、MySQL 连接器的 schema history 和源日志，分开规划 Kafka 主题的保留期。部署与维护范围还包括连接器权限和消费者的 schema 兼容。 [Debezium MySQL 连接器](https://debezium.io/documentation/reference/stable/connectors/mysql.html)
- **常用用法**。通过 Kafka Connect 注册 MySQL 连接器，选择监听表、主题前缀和快照模式。向测试表写入数据，读取主题中的键及 `before`、`after`、`op`、`source` 字段。核对快照记录、创建、更新、删除和后续适用的 tombstone。 [Debezium MySQL 连接器](https://debezium.io/documentation/reference/stable/connectors/mysql.html)
- 恢复时已发出但未记入位点的记录可能重复。以消息键和可追踪位点核对重发记录。表主题的消息分区会影响观察到的顺序，跨分区的汇总顺序应以产品实际写入和消费行为为准。 [Debezium 故障恢复](https://debezium.io/documentation/reference/stable/connectors/mysql.html#mysql-when-things-go-wrong)
- 分别在快照和增量阶段终止连接任务，检查重发对目标的影响。模拟过期位点或缺失 schema history，验证告警、恢复备份和受控重做快照流程。

在 Java 服务中直接消费订单事件时，可使用 [Debezium Engine + PostgreSQL 实验](../../labs/debezium-postgres-events/README.md)。测试经真实 `pgoutput` 读取初始快照和三类变更，并检查事件的 `op`、主键、`before` 与 `after`。

### 搭配 PostgreSQL 事务 Outbox

订单状态和待发布事件写入同一个数据库事务。Debezium 只订阅 Outbox 表，Event Router 根据业务类型设置主题、根据订单号设置消息键，并把稳定事件 ID 放入消息头。运行 [发货事务 Outbox](../../labs/debezium-postgres-outbox/README.md)，对照回滚和提交后的数据库行数，并核对 Java Engine 收到的事件。[Outbox Event Router](https://debezium.io/documentation/reference/3.2/transformations/outbox-event-router.html)

## MongoDB Change Stream

订单状态保存在 MongoDB 时，投影消费者可通过 PyMongo 的 `collection.watch()` 读取变更。应用到看板之后持久化事件恢复令牌，重启时以相同管道传入 `resume_after`，从该事件之后继续。运行 [MongoDB 状态投影恢复](../../labs/mongodb-change-stream-resume/README.md)，观察消费者离线期间的状态更新和备注筛选，并核对恢复之后的投影。[MongoDB 恢复令牌](https://www.mongodb.com/docs/v8.0/changeStreams/#resume-a-change-stream)

## Node.js Intl.Collator

盘点清单发布乱序时，用[来源批次拒绝旧写入](../scenarios/sku-catalog-pagination.md#ordered-publish)。盘点服务重启后要继续翻页，见[SQLite 保存清单版本与行号](../scenarios/sku-catalog-pagination.md#stored)。[仓库 SKU 清单翻页](../scenarios/sku-catalog-pagination.md)时，显示相同排序位次不代表行身份相同。[实测：自然顺序 SKU 分页](../../labs/node-sku-collation-cursor/README.md)，验证独立唯一二级键。允许继续读取旧编号时见[保留上一版](../scenarios/sku-catalog-pagination.md#previous)或[限时续读](../scenarios/sku-catalog-pagination.md#expiry)。

## NumPy

[重复索引实测](../../labs/numpy-repeated-stock-index/README.md)：SKU 重复命中时先区分事件重投和真正多次变动，再累加。

盘点单行金额应在乘法前选择合适的整数宽度，再独立校验总额上限。运行 [NumPy 盘点金额](../../labs/numpy-inventory-cent-overflow/README.md) 对照乘积溢出和最终汇总。若分仓单价不同，先[按仓和 SKU 对齐封账差额与成本](../scenarios/warehouse-stocktake-reconciliation.md#valuation)。

## JavaMoney 与 Moneta

发货结算服务可以用 JavaMoney 金额对象保留币种，并按单据规则在 Moneta 中先汇总再舍入。运行 [JavaMoney 发货费用](../../labs/javamoney-shipment-invoice-rounding/README.md)，核对不同舍入顺序、美元和日元的小数位，以及混币直接相加的异常。 [JSR 354](https://jcp.org/en/jsr/detail?id=354)

## JDK DecimalFormat

[本地化运费严格导入](../../labs/jdk-localized-freight-decimal/README.md)：固定模板区域和货币，校验完整分组及小数位，再转精确金额。

## Python decimal

[订单对账](../scenarios/order-price-reconciliation.md#integer-cent-audit)展示 Decimal 相加依赖当前精度。已定稿到分的行账用整数分核对，不把一分钱舍成零。[实测](../../labs/python-order-audit-integer-cents/README.md)。

按笔取整的费用要汇总已确定的各笔金额，并[隔离佣金计提的默认异常与指数范围](../scenarios/commission-settlement-replay.md#credit-defaults)。[佣金按单入账](../../labs/python-decimal-referral-credit/README.md)对照与期间重算的结果差异；[佣金结算场景](../scenarios/commission-settlement-replay.md)另验证 PostgreSQL 的操作与流水边界。 [低精度下精确汇总和冲回](../scenarios/commission-settlement-replay.md#exact-credit-total)。

## Python JSON

当消费端需要严格 JSON 时，拒绝浮点 NaN 或无穷值，不以 0 代替业务定义中的无请求。[实测：Python 输出与 Node.js 消费看板数据](../../labs/python-json-warehouse-nonfinite/README.md)。

## JDK BigDecimal

[支付回调重复与冲突](../scenarios/payment-notify-idempotency.md)区分 Java 金额归一化与数据库持久化幂等。

付款回调先按合同规范为精确分币，再按事件 ID 核对订单和金额。运行 [JDK BigDecimal 回调重投](../../labs/jdk-decimal-callback-replay/README.md)，区别金额写法不同、真实变化和输入精度错误。

## shopspring/decimal

[双券未付取消](../scenarios/coupon-scoped-threshold.md#return-pair)用终态回执防止重复退券。[双券下单中断后](../scenarios/coupon-scoped-threshold.md#checkout-interruption)按原号核对整笔订单。多券建单返回金额却丢单时，先查[核销连接事务模式](../scenarios/coupon-scoped-threshold.md#checkout-mode)。结算系统需要把整单优惠分摊到商品行时，可用 Go `shopspring/decimal` 读取十进制金额，用 `QuoRem` 保留分币与余数。按余数和固定行 ID 补齐尾差，让对账和按行退款读同一份分摊结果。运行 [Go 整单优惠分摊](../../labs/go-decimal-invoice-discount/README.md)，核对各行合计、相同余数和异常金额。[Decimal.QuoRem API](https://pkg.go.dev/github.com/shopspring/decimal#Decimal.QuoRem) 单层接口按字符串排序。数字行号要与 MySQL 一致时，参见[限品券与满减的同余分摊](../scenarios/coupon-scoped-threshold.md#numeric-line-ties)。 [范围重叠的限品券](../scenarios/coupon-scoped-threshold.md#overlapping-coupons)按上一步余额重算。 [同库多券核销](../scenarios/coupon-scoped-threshold.md#coupon-atomic)验证第二张冲突时首张回滚。

## JDK BigInteger

已经确定订单行实付时，部分退款宜比较新旧累计应退额，避免每次独立舍入。[商品行分批退货](../../labs/jdk-biginteger-partial-refund/README.md)核对不分批与各种分批的最终金额，以及中间乘法的溢出边界。

## JDK DateTimeFormatter

[Java 月台改约地区与偏移校验](../../labs/jdk-zoned-dock-booking/README.md)：先保留请求墙钟和偏移，用 ofStrict 核对月台时区，再转 UTC，避免悄悄改成其他时间。

[跨年销售日报文件归档](../../labs/jdk-strict-settlement-date/README.md#archive-date)验证周所属年会造成同名覆盖；分区键与正文账期都用确定的日历日。

CSV 或 API 对账日先用严格解析拒绝无效日期，文件名统一使用日历年。运行 [JDK 严格对账日期](../../labs/jdk-strict-settlement-date/README.md)，对照 SMART、LENIENT 和 STRICT，以及北京时间的年末命名。

## Apache Commons CSV

发货费用 CSV 可能有 UTF-8 BOM、乱序列或带逗号和换行的备注。用 Commons IO 去掉 BOM，交给 Commons CSV 按表头名称读取，校验重复及缺失列，再将费用解析成 `BigDecimal`。运行 [Commons CSV + Commons IO 导入实验](../../labs/commons-csv-shipment-import/README.md)，核对两条记录和分币精度。[Apache Commons CSV 指南](https://commons.apache.org/proper/commons-csv/apidocs/index.html)。约定 UTF-8 时还应[拒绝坏字节，保留合法原文](../../labs/commons-csv-shipment-import/README.md#strict-utf8)。

## jsoup

供应商用 HTML 交付商品目录时，可用 jsoup 在商品区域内按 CSS 选择器取 SKU、名称和价格。保留少量富文本格式时，按业务需求设置许可清单，使用供应商页面地址解析相对链接。运行 [jsoup + Java 商品目录](../../labs/jsoup-supplier-catalog/README.md)，核对两件商品、精确小数及允许的标签和链接。[jsoup 选择器](https://jsoup.org/cookbook/extracting-data/selector-syntax) · [Safelist API](https://jsoup.org/apidocs/org/jsoup/safety/Safelist)

## Woodstox

承运商交付大批 XML 运单时，可用 Woodstox 的 StAX 游标逐条读，每凑够一批就写入同一个导入 ID 的暂存区。读完整份文档后再标记该导入可用。运行 [Woodstox 发货 XML 清单](../../labs/woodstox-shipment-manifest/README.md)，核对批次大小、截断文件未发布和无效包裹数的行号。[Woodstox](https://github.com/FasterXML/woodstox)

## lxml XMLSchema

先[检查月台和运单标识](../scenarios/shipment-file-import.md#dock-xml)，再用 XML Schema 的键和引用，拦住未登记月台、同站点重复包裹，再汇总。[实测：月台清单的身份约束](../../labs/lxml-dock-manifest-keys/README.md)。

## lxml XSLT

不同承运商复用同一状态码时，可以用组合键匹配由业务维护的状态表。[承运商 XML 状态转换](../../labs/lxml-carrier-xslt-routing/README.md)对照归一结果、未知码隔离和重复配置失败。

## GNU comm

同一排序规则下比较两份文本清单；成员差异和事件重复需要分别统计。[实测：漏扫、计划外和重复扫描](../../labs/gnu-comm-shipment-reconcile/README.md)。

## GNU sort

分仓导出声明已排序时，先用相同的 locale、分隔符与键逐个核对，再用 `sort -m` 合并。[仓库发货分片](../../labs/gnu-sort-shipment-merge-check/README.md)对照返回 0 却少计与拒绝更新、修复后的汇总。

## Python Counter

[盘点扫码重传与分仓盈亏](../scenarios/warehouse-stocktake-reconciliation.md)按流水判断重放，按仓和 SKU 列差额。封账后查[迟到件归档](../scenarios/warehouse-stocktake-reconciliation.md#late)。封账前区分[设备离线和明确零笔](../scenarios/warehouse-stocktake-reconciliation.md#devices)。

分仓 SKU 的偏差不能用总净额替代。[有符号盘点差](../../labs/python-counter-inventory-balance/README.md)对照减号只保留正值和 subtract 的完整两侧差额。封账后查[迟到件复核](../scenarios/warehouse-stocktake-reconciliation.md#review-decision)。

## Python csv

[CSV 运单修改的显式动作](../../labs/python-csv-tracking-actions/README.md)：不同读端会合并空值与空串，KEEP、CLEAR、SET 不依赖引号。

字典列映射前校验唯一表头，每行核对列数及业务关系。[发货批次模板](../../labs/python-csv-shipment-schema-gate/README.md)先拒绝同名列，再用[独立出库明细](../scenarios/shipment-file-import.md#csv-line-manifest)识别漏行和等量错配。

## Python gzip

完整解压后发现缺失片段时，不应覆盖已有报表。运行 [Python gzip 报表完整验收](../../labs/python-gzip-report-completeness/README.md)，核对尾截断、丢失完整段及按行数发布。

发货文件能解压却缺单时，先查[读取中断与同名发布](../scenarios/shipment-header-pagination.md#gzip-publish)。重跑相同 CSV 时，gzip 的时间和文件名也可能改变压缩摘要。运行 [可复核 gzip 发货清单](../../labs/python-reproducible-gzip-export/README.md)，区分头部差异、真正业务更改和归档损坏。

## JDK Properties

按文件合同用明确的 Reader 解码，校验面单标题和运单再启用。[中文面单配置](../../labs/jdk-properties-shipment-charset/README.md)对照普通 UTF-8、BOM、旧转义与错误文件。

## Python ElementTree

完整消费运单结束事件后，把已处理的节点从父节点移除。[发货 XML 整批验收](../../labs/python-elementtree-shipment-detach/README.md)对照根引用和文件截断。

## Java StAX

承运商 XML 的纯文本运单元素可能含多个文本事件，用 `getElementText()` 完整读取并核对命名空间。运行 [StAX 运单字段](../../labs/jdk-stax-shipment-tracking/README.md)。

## JDK ZIP

[发货 ZIP 中央目录和逐表核对](../../labs/jdk-shipment-zip-directory/README.md)对照流式读全成员但尾部缺失，只在归档内容通过后替换旧报表。

## Python zipfile

不同承运商共用库时看[承运商范围内防重](../scenarios/shipment-export-filter.md#carrier-receipt)。发货包重传时先看[同批逐票核对与跨批防重](../scenarios/shipment-export-filter.md#zip-receipt)。接收归档报表时先核对成员清单和唯一性，再用已核准成员读取。运行 [ZIP 发货报表成员验收](../../labs/python-zip-shipment-members/README.md)，看同名报表和多缺成员的拒绝。另查[清单行数误收](../scenarios/shipment-export-filter.md#manifest-rows)。

## Go bufio.Scanner

用 Scanner 读逐行发货导出时，长行错误不是正常文件结束。运行 [Go Scanner 发货报表](../../labs/go-scanner-shipment-report/README.md)，核对有界缓冲、长行和不发布部分件数。

## Go encoding/csv

[发货 CSV 字节断点续读](../../labs/go-csv-shipment-offset/README.md)：用 InputOffset 而不是文件预读位置，绑定原件、模板和业务提交。

开启 `ReuseRecord` 后，应在下一次读取前复制仍要保留的数据。运行 [Go CSV 批量发货](../../labs/go-csv-shipment-row-reuse/README.md)，对照误覆盖、行快照和坏行拒绝。

## Zstandard

发货 CSV 可以经 Go 流式写成 `.csv.zst`，接收方再边解压边解析，核对发送端提供的记录数和原始字节摘要。运行 [Zstandard + Go 仓库 CSV](../../labs/zstd-warehouse-csv-export/README.md)，观察文件大小、带换行字段的记录数，以及截断或清单不符时的错误。 [klauspost/compress Zstandard](https://pkg.go.dev/github.com/klauspost/compress@v1.20.5/zstd)

每条事件独立发送时可试共享字典，记得把字典下发的大小和旧版本保留算进去。[库存事件字典](../../labs/zstd-stock-event-dictionary/README.md)对照普通压缩、正确字典和不匹配的字典。 [字典补齐后重放库存](../scenarios/stock-display-out-of-order.md#dictionary-replay)按业务版本防止重新上架。

### 核对拼接压缩帧的边界

单帧解压可能只返回第一仓的结果；多帧报表另核对帧完成、约定帧数和摘要。[实测：Python Zstandard 拼接帧](../../labs/zstd-warehouse-frame-boundaries/README.md)。

[解压管道退出 0 仍不能发布](../scenarios/shipment-file-import.md#zstd-pipeline-publish)：zstd 退出、业务逐票清单和原子发布分别核对。[CLI 实测](../../labs/zstd-warehouse-frame-boundaries/README.md#cli-publication-gate)。

## Werkzeug

[单份发货表断点续传](../scenarios/shipment-file-import.md#byte-resume)按已验完整块重取偏移，SQLite 保留进度。见[第 51 块强停、补交和登记](../../labs/openpyxl-shipment-text-ids/README.md#byte-resume)。

[分仓表迟交与补扫](../scenarios/shipment-file-import.md#expire-workbooks)从首份有效表入库计时，重传不续期。原清单异常先保留，继续处理其余批次。见[回环 HTTP 与 SQLite 联调](../../labs/openpyxl-shipment-text-ids/README.md#expire-workbooks)。 若时钟回拨后迟交仍被受理，查[哪些批次已提交到期标记](../scenarios/shipment-file-import.md#clock-rollback)。

[两仓分次交发货表](../scenarios/shipment-file-import.md#resume-workbooks)时每次验一份，重启后查缺仓，收齐才登记。见[并发补交与提交失败恢复](../../labs/openpyxl-shipment-text-ids/README.md#resume-workbooks)。若决定[撤回未齐批次](../scenarios/shipment-file-import.md#cancel-workbooks)，按已确认的进度取消，保留原号以阻止两个入口重开。

[发货撤回归档后继续拒收](../scenarios/shipment-file-import.md#cancel-archive)先升级读端，再在同一 SQLite 事务移动取消凭证。

[两仓同名发货表一次上传](../scenarios/shipment-file-import.md#multipart-batch)要保留重复出现的文件字段，按分片号验单。见[回环 HTTP、超限清理及断线查回执](../../labs/openpyxl-shipment-text-ids/README.md#multipart-batch)。

## openpyxl

[仅导出勾选的发货单](../scenarios/shipment-header-pagination.md#frozen-xlsx-selection)由 MySQL 绑定请求范围并冻结行，openpyxl 从冻结行生成原件，重试不扩大导出范围。

[发货合并运单列](../scenarios/shipment-file-import.md#merged-waybill)先[检查非首格残留值](../scenarios/shipment-file-import.md#merge-content)，再在合法纵向合并范围内读取左上角，逐行对照批准清单，拒绝裸空白和错票。见[两票三行实测](../../labs/openpyxl-shipment-merged-waybill/README.md)。清单一致仍需[核查隐藏明细](../scenarios/shipment-file-import.md#visible-detail)和[已保存筛选条件](../scenarios/shipment-file-import.md#saved-filter)。

[单份发货 XLSX 续传后验单](../scenarios/shipment-file-import.md#byte-resume)先核对原件摘要，再逐项比对独立出库清单。见[42 万行实测与核账 SQL](../../labs/openpyxl-shipment-text-ids/README.md#byte-resume)。

[发货表换批重传](../scenarios/shipment-file-import.md#waybill-ownership)可按供应商限制一票只归一批，保留同批多行。见[旧账检查、并发与整批回滚](../../labs/openpyxl-shipment-text-ids/README.md#waybill-ownership)。 另见[跨承运账户同号运单在 MySQL 的隔离](../scenarios/shipment-file-import.md#mysql-carrier-account-ownership)。

[多份同名发货表怎样整批登记](../scenarios/shipment-file-import.md#multi-file-batch)用独立清单按仓逐份验收，再由 SQLite 一次提交明细与回执。见[错仓、末行回滚与并发重放](../../labs/openpyxl-shipment-text-ids/README.md#multi-file-batch)。

只读模式会用工作表的声明范围。如果[首条发货记录正常但漏掉尾行](../scenarios/shipment-file-import.md#short-sheet-range)，先重置读取范围，再按[独立出库清单逐项核对](../../labs/openpyxl-shipment-text-ids/README.md#batch-integrity)。声明为 `A1:A1` 时另见[发货清单重扫对照](../../labs/openpyxl-shipment-dimension/README.md)。

[两列发货表右侧还有运单](../scenarios/shipment-file-import.md#strict-columns)时，先检查所有实际列，再比对清单。见[隐藏列、分仓补交与字节提交实测](../../labs/openpyxl-shipment-text-ids/README.md#strict-columns)。

发货金额不能直接用 Excel 旧公式缓存。运行 [openpyxl 结算公式缓存对照](../../labs/openpyxl-shipment-formula-cache/README.md)，核对缓存值、字面量输入和服务端计算差异。件数与单价互换仍可能同额，见[独立底单核对](../scenarios/shipment-file-import.md#settlement-inputs)。

第三方 XLSX 的运单号应核对实际单元格类型，而不是只看格式。运行 [openpyxl 文本运单号导入](../../labs/openpyxl-shipment-text-ids/README.md)，对照前导零、相邻长 ID 以及数字格式无法恢复原值的例子。

工作簿选择 1900 或 1904 日期系统时，依据文件自己的 epoch 解码，再按仓库时区换算。[发货时间导入](../../labs/openpyxl-warehouse-date-epoch/README.md)对照同一日期对应的不同序列号。 仅有日期也可能解码成零点，见[发货整秒模板](../scenarios/shipment-file-import.md#dispatch-seconds)。 遇到夏令时，查[海外仓发货时间核对](../scenarios/shipment-file-import.md#dispatch-zone)。

## Apache POI

[POI 发货文件原回执](../../labs/poi-shipment-literal-id/README.md#lost-upload-receipt)：小表导入用 MySQL 同事务记下首次条数，HTTP 回包丢失后支持按原请求号[只读查询已提交回执](../../labs/poi-shipment-literal-id/README.md#query-original-receipt)，同号、同内容重试仍可用；[同号并发上传](../../labs/poi-shipment-literal-id/README.md#concurrent-upload-receipt)另验争锁、换表冲突及首份回滚，区分第一份请求和第一份已提交结果。

[AutoPOI 发货页签与归档](../../labs/autopoi-shipment-sheet/README.md)：按可见业务页导入，分别核对解析行、MySQL 事务与归档文件；上传端见[只获取与关闭同一流](../scenarios/shipment-file-import.md#multipart-stream-owner)；[发货 Excel 场景](../scenarios/shipment-file-import.md)。

导入稀疏工作表时按真实单元格地址而不是回调顺序归位。运行 [Apache POI SAX 读稀疏列](../../labs/poi-sax-shipment-sparse/README.md)，核对 B3 缺失与 C4 数量为 0 的不同错误。

运营需要导出发货明细 XLSX 时，可以用 `SXSSFWorkbook` 控制写入过程中保留的行窗口，较早的行随数据追加刷到临时文件。运行 [Apache POI + Java 明细导出](../../labs/apache-poi-shipment-export/README.md)，核对已刷行、最终工作簿的首尾记录和工作簿关闭后的临时文件数量。超过单表行数时见[发货明细跨表续写和同名发布](../scenarios/shipment-header-pagination.md#xlsx-rollover)，按全局序号核对所有页签的运单号、仓库与包裹数。若仓库要求[整张发货单留在同一页签](../scenarios/shipment-header-pagination.md#xlsx-whole-shipment)，核对[SQLite 计数与 POI 按组换表](../../labs/apache-poi-shipment-export/README.md#xlsx-whole-shipment)。来源会变时看[MySQL 快照与成品摘要联调](../scenarios/shipment-header-pagination.md#waybill-snapshot)。[POI SXSSF](https://poi.apache.org/components/spreadsheet/how-to.html#sxssf)

[发货 XLSX 只含前十张单或跨页金额不一致](../scenarios/shipment-header-pagination.md#xlsx-parent-pages)时，先查主单是否翻完、是否共用快照。若主单已分页但单张有大量明细，写入行窗口外还要限制数据库返回批次。见 [MySQL 明细游标 + POI 完整导出](../../labs/mysql-poi-shipment-detail-export/README.md)，对照一次全取、只取首批和循环续查。需要小批原件重下时见[冻结行、唯一发布与同字节下载](../scenarios/shipment-header-pagination.md#frozen-xlsx-retry)。

**只允许原始文本的发货标识**：运行 [POI 运单字面量验证](../../labs/poi-shipment-literal-id/README.md)，区分相同格式化文字的文本、数值、公式和缺格。另见 [POI＋MySQL 导入](../../labs/poi-shipment-literal-id/README.md#mysql-import)：长订单号及行号后缀原样落库，冲突整批回滚；[重复中文表头](../../labs/poi-shipment-literal-id/README.md#duplicate-headers)先报两格坐标再拒绝全表。上传入口另用 [Spring multipart 单文件实测](../../labs/poi-shipment-literal-id/README.md#multipart-single-workbook)，确认不因扁平化或循环提前返回而漏处理。

## Apache Arrow

[统一新旧 Parquet 支付时间](../../labs/arrow-duckdb-payment-day/README.md)：PyArrow 保留时间语义并[拦截金额和时间缺失](../scenarios/daily-sales-day-boundary.md#payment-null)，DuckDB [排除目录同名列覆盖](../scenarios/daily-sales-day-boundary.md#payment-directory)并按来源规范后可[对照独立清单查漏单重单](../scenarios/daily-sales-day-boundary.md#payment-manifest)，再做北京时间日报。

字典批次导出时使用 [PyArrow 固定对账 schema](../../labs/arrow-parquet-late-fee/README.md)，避免首行缺字段造成 Parquet 整列丢失。

导出进程分批产生发货记录时，可将 schema 与列式批次通过 Arrow IPC stream 传给报表进程。DuckDB 注册 PyArrow 的 `RecordBatchReader`，用 SQL 对不同批次的已发货金额做十进制汇总。运行 [Apache Arrow + DuckDB 发货流实验](../../labs/arrow-duckdb-shipment-stream/README.md)，核对通过独立进程管道送来的发货号、金额与类型。[Arrow IPC](https://arrow.apache.org/docs/python/api/ipc.html) · [DuckDB 查询 Arrow](https://duckdb.org/docs/stable/guides/python/sql_on_arrow)

**对账 CSV 转 Parquet**：运行 [PyArrow 严格类型与 DuckDB 校验](../../labs/arrow-csv-settlement-parquet/README.md)，验证[零单与少行](../scenarios/shipment-export-filter.md#settlement-count)、运单文本、Decimal 金额、非法值与[写入失败后保留上版](../scenarios/shipment-export-filter.md#settlement-replace)。

### 按字符串保留仓库分区键

Hive 风格目录的编号是业务标识时，不让 Arrow 自动推断成数字。运行 [PyArrow 仓库分区类型](../../labs/arrow-hive-warehouse-key/README.md)，核对 000042 与 42 的费用分开，以及无法从旧目录提前判断的记录仍为 NULL。

### 核对分批字典编码的仓库名

不同 chunk 的同一个索引值可以指不同仓库。合并后解码名称，或者统一字典再统计。[实测：两批字典列分仓对账](../../labs/arrow-warehouse-dictionary-codes/README.md)。

## Python heapq

各仓导出已有相同排序规则时，用 `heapq.merge` 按完整键归并各路流。运行 [多仓发货 CSV 归并](../../labs/python-heapq-shipment-export/README.md)，核对跨仓同秒顺序，以及遇到逆序或重复键时保留已发布报表。

## Python zoneinfo

日报任务用仓库的 IANA 时区把当地当天和次日零点分别转换成 UTC 查询边界；数据库保留 UTC 事件时间并按左闭右开范围过滤。这样即使自然日因夏令时只有 23 小时或有 25 小时，运单也不会因固定 24 小时窗口漏算或跨日。运行 [Python zoneinfo + SQLite 发货日报](../../labs/zoneinfo-shipment-day/README.md) 对照上海月界、洛杉矶短日与长日。

### 拦截月台预约的无效当地时间

时区换版后[核对司机的改约选择](../scenarios/dock-slot-booking.md#zone-choice)，再用[单车位改约事务](../scenarios/dock-slot-booking.md#zone-move)核对版本和容量。

[月台时间校验](../../labs/zoneinfo-dock-local-time/README.md)区分跳时与重复小时；先确定 UTC 预约区间，再送数据库做容量检查。单车位分别填写起止时刻时，查[跨回拨预约与改约](../scenarios/dock-slot-booking.md#local-booking)。既有预约切换时区库前先做[两版规则复核](../scenarios/dock-slot-booking.md#zone-upgrade)。

### 分开回拨时重复的发货小时

[重复小时发货看板](../../labs/zoneinfo-shipment-repeated-hour/README.md)对照当地 `datetime` 键合并两桶与 UTC 键完整分桶；本地展示保留偏移。

## pandas

对账需要区分真实零、金额未知和未上报时，运行 [pandas 到账覆盖](../../labs/pandas-warehouse-coverage/README.md)，核对分组保留的源行和金额。[分开已知小计和整仓实收](../scenarios/shipment-reconciliation-freshness.md#fee-coverage)，有金额未归仓时暂停本批金额发布。重传可能掩盖缺票时先做[逐票核对](../scenarios/shipment-reconciliation-freshness.md#ticket-coverage)。

组合支付对账出现空支付号或前导零丢失时，先查[收款 CSV 原文和归行](../scenarios/order-price-reconciliation.md#receipt-csv)。

[订单行历史核价](../scenarios/order-price-reconciliation.md)先[核对报价时间精度](../scenarios/order-price-reconciliation.md#raw-clock)，再按仓和 SKU 匹配，区分下单时所知、之后补录和成交快照。见 [pandas 生效时间与接收时间回放](../../labs/pandas-effective-price-at-order/README.md#receipt-cut)。暂停报价时先确认[撤价的生效范围](../scenarios/order-price-reconciliation.md#withdrawal)，按[动作列与可空金额的示例](../../labs/pandas-effective-price-at-order/README.md#withdrawal)区分撤价和真实零元。仅作废某一版时，[按原版本和作废接收时点复核订单](../scenarios/order-price-reconciliation.md#cancel-revision)。用券后若总额对得上却怀疑行间错记，按[优惠前单价和折后商品行分开对账](../scenarios/order-price-reconciliation.md#discount-audit)。 [每笔支付是否列全本单商品行](../scenarios/order-price-reconciliation.md#full-payment-lines)。

组合支付还要[区分报价恢复和分录更正](../scenarios/order-price-reconciliation.md#restore-payments)。供应商撤销作废通知时，查[按获知时间恢复报价](../scenarios/order-price-reconciliation.md#reinstate)。[同款零售价和会员价一起核对](../scenarios/order-price-reconciliation.md#price-book)时，在仓和 SKU 之外还要按原行价目表区分首次接收、撤价和作废范围。[pandas 混批回放](../../labs/pandas-effective-price-at-order/README.md#price-book)对照逐册结果。多份渠道文件先验[交付分片](../scenarios/order-price-reconciliation.md#receipt-parts)。整单、逐笔和逐行都对仍怀疑渠道记错时，用[独立计划核对每笔归行](../scenarios/order-price-reconciliation.md#payment-lines)，见 [pandas 差异表](../../labs/pandas-effective-price-at-order/README.md#payment-lines)。

[整行阶梯单价](../scenarios/order-price-reconciliation.md#tier-pricing)先按生效和接收时间选整版，再查原行件数对应的起点。见 [pandas 撤档和追溯修订核对](../../labs/pandas-effective-price-at-order/README.md#tier-pricing)。

[发货数量合计变负](../scenarios/shipment-file-import.md#units-range)时，先检查原始件数和整批范围。多次导出有重叠时，用 [pandas 与 SQLite 跨批登记](../scenarios/shipment-file-import.md#persist-lines)。核对多承运商发货明细时，按承运商和订单号关联订单头，校验多对一并拒绝空键，避免重复头扩大件数。运行 [pandas 发货关联校验](../../labs/pandas-shipment-join-guard/README.md)，对照[发货文件导入](../scenarios/shipment-file-import.md#line-guard)中正常 4 件、重复明细 6 件与重复头 7 件。

双源可能重复上报时先查[成功收款流水](../scenarios/signup-payment-ltv.md#capture)。按日计算新用户消费时，先固定注册批次人口，再在完整观察窗口计算分日金额和累计 LTV。运行 [pandas 首日消费与累计 LTV](../../labs/pandas-cohort-day-window/README.md)，对照首日 9 分与累计 207 分的不同含义。 与 MySQL 人均不一致时按[同批 LTV 复核](../scenarios/signup-payment-ltv.md#same-snapshot)检查截点、双源完整性和舍入。

## Polars

[按原仓号核对周报](../scenarios/shipment-reconciliation-freshness.md#weekly-warehouse)时，先声明仓号为字符串，保留前导零。若导出范围重叠，先[识别同票冲突](../scenarios/shipment-reconciliation-freshness.md#weekly-overlap)。运费明细分在多个 CSV 时，可用 Polars `scan_csv` 先构建懒执行查询，筛选已发货状态，在北京时间取周一日期后按周和仓库汇总分币。运行 [Polars 发货周报](../../labs/polars-shipment-weekly/README.md)，核对日期右边界、四组仓库结果和优化计划里的列裁剪、筛选下推。[Polars LazyFrame 优化](https://docs.pola.rs/user-guide/lazy/optimizations/)

### 用关联基数校验防止运费重复计入

按商家与仓库的复合键做左连接时，可用 Polars `validate="m:1"` 确认档案侧每个键最多一行。运行 [Polars 运费对账](../../labs/polars-shipment-join-cardinality/README.md)，对照缺档案的费用保留、重复档案造成的金额放大，以及启用校验后的错误。 [Polars LazyFrame.join](https://docs.pola.rs/api/python/stable/reference/lazyframe/api/polars.LazyFrame.join.html)使用上次导出重跑时，先[清掉旧仓名和匹配标志](../scenarios/shipment-export-filter.md#warehouse-refresh)。

## dbt Core

运费对账可用 dbt 管理 SQL 模型和数据测试，让 DuckDB 根据运单号合并修订。先保留当前批次的最高修订，再按目标表的修订号过滤旧数据。运行 [dbt Core + DuckDB 发货费用](../../labs/dbt-duckdb-shipment-revisions/README.md)，核对首次构建、更新、晚到修订和同批重跑。 [dbt 增量模型](https://docs.getdbt.com/docs/build/incremental-models)

## SQLGlot

将旧 SQLite 日报迁移到 DuckDB 时，可以在 Python 中指定原方言和目标方言，用 SQLGlot 生成 SQL。将同一批发货数据写入两个测试库，分别运行原查询和转换查询，核对日期、金额和列名。运行 [SQLGlot 发货日报迁移实验](../../labs/sqlglot-shipment-report/README.md)，观察 `STRFTIME` 参数、标识符和实测输出。[SQLGlot](https://github.com/tobymao/sqlglot)

## Apache Calcite

Java 服务要给自定义发货数据源提供 SQL 查询时，可以使用 Calcite `FilterableTable` 承接可执行过滤。适配器可以先做仓库筛选，完整条件仍由 Calcite 按协议求值。运行 [Calcite 发货过滤](../../labs/calcite-shipment-filter-pushdown/README.md)，核对适配器交出的行、保留的条件和 JDBC 结果。[Calcite FilterableTable](https://calcite.apache.org/javadocAggregate/org/apache/calcite/schema/FilterableTable.html)

## QuestDB

发货记录可能延迟上报时，通过 HTTP ILP 写入实际业务发生时间，用 QuestDB 的指定时间戳和 `SAMPLE BY` 按事件发生时间查询。运行 [QuestDB + HTTP ILP 乱序发货](../../labs/questdb-shipment-event-time/README.md)，按不同顺序逐条写入，核对 SQL 的实际排序和 UTC 分钟总量。[QuestDB 指定时间戳](https://questdb.com/docs/concepts/designated-timestamp/)

## Delta Lake 与 delta-rs

仓库导出的发货行有递增版本时，可先用 PyArrow 组织批次，再用 delta-rs 按 `shipment_id` 合并到 Delta Lake 表，已有行只在收到更高版本时更新。运行 [Delta Lake 发货批次 MERGE](../../labs/delta-rs-shipment-merge/README.md)，核对真实 Parquet、金额及重放前后的事务记录。[delta-rs MERGE](https://delta-io.github.io/delta-rs/latest/usage/merging-tables/)

## Apache Iceberg

把结账报表对应的 Iceberg 快照编号保留下来，可在新一批金额更正提交后复跑当时的计算。运行 [PyIceberg 发货金额快照](../../labs/iceberg-shipment-snapshots/README.md)，用 SQLite catalog 重新打开表，读取两个真实 Parquet 快照，核对订单、金额和结账标签。[Iceberg 快照与保留](https://iceberg.apache.org/spec/#snapshot-retention-policy)

## Apache SeaTunnel

- 适合通过 Source、Transform、Sink 组合完成异构迁移、批量装载或 CDC 同步。优先确认具体连接器能否处理全量与增量衔接、类型映射、主键 upsert、删除和 DDL，并核查引擎与连接器版本的兼容性。 [SeaTunnel CDC 管道](https://seatunnel.apache.org/docs/architecture/cdc-pipeline-architecture/)
- **常用用法**。用 `env` 设置执行模式，配置 `source` 和 `sink`，需要字段转换时加 `transform`。可先跑 `FakeSource` 到 `Console` 观察字段映射，再换成目标连接器，用固定样本核对导入、更新和删除。 [SeaTunnel 入门](https://seatunnel.apache.org/docs/getting-started/overview/) · [作业配置](https://seatunnel.apache.org/docs/getting-started/job-configuration-guide/)
- 某个 sink 是否能在恢复时避免重复影响，取决于该连接器的实现、启用的提交模式和外部目标能力。验证 checkpoint 后能否从可回放源续读，以及事务提交或按键幂等能否处理重放。多个 sink 各自恢复成功，仍需分别做结果核对。 [SeaTunnel 连接器能力](https://seatunnel.apache.org/docs/introduction/concepts/connector-v2-features/)
- 在写入目标后中断任务，核对恢复后的行数、最后版本和删除结果。做一次目标不可用后追平，并验证来自源端的新字段如何进入目标。

## Apache Camel

Camel 用路由连接文件、消息队列和 HTTP 等输入输出。配置 `from` 端点接收数据，按需映射消息，再用 `to` 端点发送。通过 `onException` 识别可重试错误并限制次数。File 消费端可在处理成功后移动文件。[路由入门](https://camel.apache.org/manual/getting-started.html) · [File 组件](https://camel.apache.org/components/4.18.x/file-component.html)

运行 [Camel 文件到 HTTP 导入实验](../../labs/camel-file-http-import/README.md)，检查 503 后的请求正文以及接口确认前后的文件位置。

订单事件在路由重启后可能再次到达。让 Camel Idempotent Consumer 用稳定事件 ID 和持久 JDBC 仓库判断重复，再写业务历史。运行 [Camel JDBC 去重实验](../../labs/camel-jdbc-event-dedup/README.md)，用不同 Context 复读 H2 文件，核对业务写入与仓库键。[Camel Idempotent Consumer](https://camel.apache.org/components/4.22.x/eips/idempotentConsumer-eip.html)。 [去重记录后、业务入账前强停](../scenarios/shipment-outbox-event.md#camel-dedup-crash)另验漏账边界及本库事务收件。

## Apache MINA SSHD 与 SFTP

Java 应用通过 Apache MINA SSHD 连接 SFTP。连接时核验从可信渠道取得的服务器主机公钥。发送方先向目标目录中的临时文件写入全部内容，关闭后更名为约定的文件名，接收方只读取最终名称。部署前用实际服务端和文件系统确认选用的重命名方式与失败处理。[Apache MINA SSHD SFTP](https://github.com/apache/mina-sshd/blob/sshd-2.20.0/docs/sftp.md)

运行 [SFTP 对账文件交付实验](../../labs/sftp-staged-upload/README.md)，核对主机公钥错误时连接被拒绝，临时文件消失后最终 CSV 的字节完全一致。

## 运行检查

记录测试使用的版本、源和目标连接器、启动模式、恢复位点及日志保留期。对全量加增量任务，用相同主键做插入、更新和删除，按同一同步水位核对源端与目标端。对支持恢复的任务，记录重启前后的位点、重复记录和目标最终状态。需要验证 exactly-once 时，指定一个目标和写入模式，在写入与位点确认之间中断任务，比较重放前后的最终结果。

[发货 CDC 行镜像](../scenarios/shipment-outbox-event.md#cdc-row-image)：只改状态时区分缺列与显式清空；用 [MySQL 实验](../../labs/mysql-shipment-row-image/README.md)核对历史运单号是否仍具备。

[Canal TCP 行镜像联调](../../labs/canal-shipment-row-image/README.md)：跟到 Java 客户端检查运单字段是否存在、是否显式为 NULL；不涵盖 MQ 转换。

[RocketMQ 发货行镜像两种模式](../../labs/canal-rocketmq-shipment-replay/README.md#shipment-mq-row-images)：检查 Flat JSON 与二进制里的缺列、显式 NULL 与历史运单。
