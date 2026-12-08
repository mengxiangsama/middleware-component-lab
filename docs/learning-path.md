# 中间件学习路线

按手头的业务场景选择一条路线。消息路线可以直接运行仓库的 RocketMQ、Spring Modulith 和 NATS JetStream 实验，其余路线可沿组件分册的接入步骤，在测试环境完成练习。

| 场景 | 留下的验证结果 |
| --- | --- |
| [仓区配额热更新](scenarios/warehouse-quota-reload.md) | 核对仓级必填层、重复键和坏配置不覆盖旧值 |
| [关闭通知对账](scenarios/payment-notify-idempotency.md#closed-reconciliation) | 核对状态不足、全退与未付超时的分类，订单与预留不变 |
| [佣金结算重放](scenarios/commission-settlement-replay.md) | 核对一次结算两条流水、并发重放和已计提月汇总 |
| [支付回调重复与冲突](scenarios/payment-notify-idempotency.md) | 核对同事件重投、异额拒绝及订单只产生一条待履约记录 |
| [未付款订单到期关单](scenarios/order-unpaid-timeout.md) | 核对到期边界、付款竞争及库存只归还一次 |
| [快递下单结果未知](scenarios/carrier-create-unknown.md) | 原号查询、重复码、空结果与父子运单身份 |
| [发货任务超时重领](scenarios/shipment-task-lease-recovery.md) | 核对跳锁、到期接管和旧代回执被拒 |
| [发货落库后发布事件](scenarios/shipment-outbox-event.md) | 核对已提交明细与待发事件件数 |
| [订单落库后发消息](#消息投递与事务) | 按订单 ID 核对本地事务、回查结果和消费日志 |
| [订单库和库存库一起提交或回滚](../labs/seata-at-jdbc/README.md) | 核对全局事务 ID、两个库的回滚日志和最终业务状态 |
| [同一服务内订单支付后发积分](../labs/spring-modulith/README.md) | 核对已支付订单、失败投递重投和积分流水 |
| [商品详情读得快、列表搜得到](#缓存与检索) | 分别记录源数据更新后缓存和搜索结果的刷新时间 |
| [两人编辑同一个商品](../labs/mybatis-plus-optimistic-lock/README.md) | 对照两份旧表单、更新影响行数和重新读取后的版本 |
| [不同商家共用订单表](../labs/mybatis-plus-tenant-id/README.md) | 核对租户范围、跨租户更新结果和新增订单的雪花 ID |
| [订单列表翻页时不断有新数据](../labs/jooq-seek-pagination/README.md) | 对照偏移分页、双字段游标和每页订单 ID |
| [关单、对账和历史补跑](#任务调度与补跑) | 对同一业务日期执行两次，核对最终结果与重复处理次数 |
| [把数据库变更同步到下游](#数据同步与恢复) | 对账全量与增量数据，记录断开重连后的恢复位置 |
| [下游变慢或发布新版本](#服务保护与灰度) | 比较稳定版本和灰度版本的路由结果、延迟和错误率 |
| [定位一次请求在哪一跳变慢](#指标日志与链路) | 从异常指标找到样本链路，再关联同一次请求的日志 |

## 消息投递与事务

先读 [RocketMQ 事务消息](components/messaging.md#订单事务消息)，弄清半消息、本地事务和回查的先后关系。需要比较消费确认与历史重放时，再看 [RabbitMQ](components/messaging.md#rabbitmq) 和 [Kafka](components/messaging.md#apache-kafka)。选型时分别记录顺序约束的范围、失败后的重试方式和允许回放的时间窗口。

Java 服务要把阻塞库存核验交给进程内 worker 时，运行 [Vert.x Event Bus](../labs/vertx-shipment-eligibility/README.md)，核对工作线程和调用方收到的不同应答。

发货服务要等同一运单的包裹全部扫齐时，运行 [Spring Integration Aggregator](../labs/spring-integration-shipment-aggregator/README.md)，检查交错运单、重复扫描和齐件后的输出。

排查订单事件发出后没到队列时，运行 [RabbitMQ + Java 发布确认](../labs/rabbitmq-publisher-confirms/README.md)，同时记录 Broker 确认、无路由返回和队列内容。

发货任务耗时不均时，运行 [RabbitMQ 预取与手动确认](../labs/rabbitmq-worker-prefetch/README.md)，同时查看待投递、未确认和两个 Worker 的实际结果。

发货 Worker 按仓库和承运类型分工时，运行 [Artemis 消费者 selector](../labs/artemis-shipment-selector/README.md)，核对投递依据、未匹配消息和队列最终内容。

需要在同一 Artemis 队列混合即时发货和延时提醒时，运行 [Jakarta JMS 调度投递](../labs/artemis-scheduled-shipment-delivery/README.md)，核对到期时间及先后接收的消息。

订单服务和发货服务需要分开授权时，运行 [RabbitMQ vhost 与 Java 权限实验](../labs/rabbitmq-shipment-permissions/README.md)，比较合法的发货事件与 Broker 的拒绝回复。

按[本地实验步骤](../README.md#run-locally)启动服务。用 `docker compose ps -a` 查看 `broker` 和 `topic-init` 的状态，确认 Broker 健康且主题初始化以状态码 0 退出，再分别发出三种请求。每次保存响应中的 `orderId`，用它关联查询结果和应用日志。

| 请求中的 `outcome` | 对照结果 |
| --- | --- |
| `COMMIT` | 查询订单返回 200，随后可在应用日志中看到该订单的消费记录。 |
| `ROLLBACK` | 查询订单返回 404，应用记录该订单的回滚。 |
| `UNKNOWN` | 查询订单返回 200。等待应用记录回查结果为 `COMMIT`，随后核对该订单的消费记录。 |

对照[事务监听器](../src/main/java/io/github/rocketmqtx/transaction/OrderTransactionListener.java)看回查如何读取本地事务结果，再看[消费实现](../src/main/java/io/github/rocketmqtx/consumer/OrderMessageConsumer.java)如何用消息 ID 和 `consumed_event` 的主键处理重复投递。如果还需要处理生产者重复发出的同一业务事件，练习为该事件选择稳定的业务幂等键。关单或对账任务也可以复用这个思路。

需要按订单依次处理创建、支付和发货时，运行 [RocketMQ 订单顺序消息实验](components/messaging.md#订单顺序消息)，按订单核对事件序列、队列号和队列位点。

需要在同一个订阅下让两个消费者分摊订单时，运行 [Pulsar Key_Shared + Java](../labs/pulsar-key-shared/README.md)，按订单号核对接收者和状态顺序。接着用 [AUTO_SPLIT 掉线接手](../labs/pulsar-key-shared/README.md#auto_split-消费者接手) 对照 A、B 收到的 Message ID。

Pulsar 消费者需要隔离反复失败的事件时，运行 [Pulsar Shared 重试与死信](../labs/pulsar-shipment-dead-letter/README.md)，对照主主题、重试主题和死信主题，再确认后续订单可以收到 broker 回执。

希望在等待一笔失败单重投时继续消费时，运行 [NSQ + Go](../labs/nsq-shipment-requeue/README.md)，对照消息 ID、投递次数以及 broker 的延迟和处理计数。

需要给已在线仓库页面发送不同主题通知时，运行 [ZeroMQ + JeroMQ](../labs/zeromq-warehouse-subscription/README.md)，核对收到订阅前缀后才发布、各仓接收到各自消息。

库存 Worker 连接 NATS 前需要验证身份时，运行 [NATS NKeys + Go](../labs/nats-nkey-stock-auth/README.md)，核对握手、库存消息及连接拒绝。

结算需要马上获得库存查询结果时，运行 [Core NATS + Go](../labs/nats-core-request-reply/README.md)，核对单请求分配给哪个在线实例，以及无订阅者和应答超时的差别。

Kafka 发货消费者需要隔离重试耗尽的订单时，运行 [Spring Kafka 死信实验](../labs/spring-kafka-shipment-dlt/README.md)，核对失败订单的记录、原位点及同分区下一条消息。

订单和物流事件需要按事件时间关联时，运行 [Kafka Streams 订单运单 Join](../labs/kafka-streams-shipment-join/README.md)，对照宽限范围内和超期到达的相同运单。

发货生产者使用 Kafka 事务时，运行 [Kafka 提交与中止可见性](../labs/kafka-shipment-transaction-visibility/README.md)，对照两种消费隔离级别分别收到的记录。

多个 Worker 需要从 Kafka 同一分区处理彼此独立的任务时，运行 [Kafka Share Group + Java](../labs/kafka-share-group/README.md)，核对两成员领取的 offset 和释放后的投递次数。

消息发布方未收到确认需要重试时，运行 [NATS JetStream 发布去重](../labs/nats-jetstream-publish-dedup/README.md)，核对重复 ACK、首次保存的消息内容和窗口结束后新序号。

需要确认提交积分后断开连接会不会重复入账时，运行 [NATS JetStream + SQLite 实验](../labs/nats-jetstream-sqlite/README.md)，将同一消息的两次投递和最终余额对照起来。

多个 Worker 都要更新批次进度时，运行 [NATS JetStream KV + Go](../labs/nats-kv-cas/README.md)，核对旧 revision 被拒绝后的重读与最终累计值。

设备需要在短时断网后继续接收指令时，运行 [Mosquitto + Paho MQTT](../labs/mosquitto-offline-qos1/README.md)，核对同 ID 重连后自动收到离线发布的消息。

设备监控需要区分维护和意外掉线时，运行 [Mosquitto MQTT 5 遗嘱](../labs/mosquitto-warehouse-last-will/README.md)，核对终端断开原因及实际状态主题输出。

## 缓存与检索

商品存于 PostgreSQL 并已有向量时，运行 [pgvector 相似商品实验](../labs/pgvector-product-search/README.md)，核对业务过滤后返回的相似商品、分数及并列顺序。

活动名单来自多个系统时，运行 [RoaringBitmap 优惠券人群](../labs/roaring-bitmap-coupon-audience/README.md)，核对重复编号、排除名单及精确恢复后的成员数量。

活动限定部分商品时，运行 [MySQL 限品优惠券门槛](scenarios/coupon-scoped-threshold.md)，区分用户持券与商品行金额资格。

Python 商品工具需要本地搜索和标题权重时，运行 [Tantivy 商品排名](../labs/tantivy-product-relevance/README.md)，对照标题和描述各自优先时的排名与搜索片段。

Java 服务直接维护本机商品索引时，运行 [Apache Lucene + Java](../labs/lucene-nrt-stock/README.md)，看新搜索是否已读到库存改动，再检查重开读者时能看到哪个提交。

用户会用多种名称搜索同一类商品时，运行 [Lucene 查询时同义词展开](../labs/lucene-query-synonyms/README.md)，在同一个索引上比较普通短语、同义短语和中间插入词的商品。

本机商品目录已经用 SQLite 存储时，运行 [SQLite FTS5 商品索引](../labs/sqlite-fts5-product-index/README.md)，核对历史回填、改名、回滚和删除前后的搜索。

本地运单页面希望随 SQL 数据变化更新时，运行 [PGlite 查询订阅](../labs/pglite-live-shipment-list/README.md)，对照事务回滚和成功提交后的回调。

需要分页导出正在更新的订单索引时，运行 [OpenSearch + Python PIT 分页](../labs/opensearch-pit-pagination/README.md)。保持查询和排序条件一致，核对中途新增或更新的订单在两种查询中的结果。

用同一批测试商品分别练习 [Redis](components/search-cache.md#redis) 的按键读取和 [Elasticsearch](components/search-cache.md#elasticsearch) 的关键词检索。有进程内热点数据时，再比较 [Caffeine](components/search-cache.md#caffeine) 和共享缓存的更新方式。

商品索引要修改 Mapping 并保留稳定的查询和写入入口时，运行 [Elasticsearch 读写别名](../labs/elasticsearch-index-alias/README.md)，核对重建、切换和旧索引里的存量值。

商品数据已入库，需要同步到搜索服务时，运行 [Elasticsearch + Python 商品批量索引](../labs/elasticsearch-bulk-retry/README.md)，观察一次批次内的成功、映射失败与失败条目补写。

如果 Java 实例需要共享一份逻辑订单状态，运行 [Hazelcast IMap + Java](../labs/hazelcast-imap-backup/README.md)，把订单状态写入分区并同步到备份，再观察主成员退出后的读取。

Hazelcast 客户端需要对库存使用 Near Cache 时，运行 [Near Cache 变更失效](../labs/hazelcast-near-cache-invalidation/README.md)，核对客户端统计和成员改值后的第一次读取。

多个任务并发更新库存展示时，运行 [Memcached CAS](../labs/memcached-cas-stock/README.md)，用两个缓存连接核对版本冲突、重试结果和缓存失效。

涉及商品价格时，先运行 [Spring Cache + Caffeine 改价实验](../labs/spring-cache-caffeine/README.md)，核对提交后只清除对应商品、回滚时原缓存仍可用。

商品列表一次读取多个 SKU 时，运行 [Caffeine getAll + JDBC](../labs/caffeine-bulk-product-prices/README.md)，比较冷读、部分命中和全部命中的实际数据库查询。

Java 服务允许热点商品短时展示旧送达时间时，运行 [Caffeine + Java HTTP](../labs/caffeine-refresh-http/README.md)，分别观察慢刷新、刷新失败与硬过期，并核对下游请求次数。

商品快照大小差异显著时，运行 [Caffeine 商品缓存权重](../labs/caffeine-weighted-product-cache/README.md)，对照替换前后的总权重，并检查超预算后的移除原因。

Go 服务的同一热点商品同时触发回源时，运行 [Go singleflight + HTTP 价格服务](../labs/go-singleflight-price/README.md)，核对请求合并、调用方取消和上游实际次数。

部署多实例后，运行 [Redis 广播失效与回源合并](../labs/spring-cache-caffeine/README.md#多实例改价通知与回源合并)，确认各实例都清除了旧价，再核对并发请求各触发几次回源。

订单应用登录后可能切到另一个实例时，运行 [Spring Session + Redis](../labs/spring-session-redis/README.md)，用同一个 Cookie 跨实例读写，再核对退出后旧 Cookie 是否失效。

先查询商品详情和列表，修改源数据中的商品名称，再分别触发缓存失效和索引更新。记录两条读路径何时返回新值，并检查缓存被清理后首次读取是否能从数据源补齐。分别为详情和搜索结果定义可接受的陈旧时间。

仓库打算把周边运单放入合单候选时，运行 [H3 配送点归组](../labs/h3-shipment-neighborhood/README.md)，分别核对网格候选和原始坐标的距离过滤。

供应商会调价而对账要用发货时的价格时，运行 [ClickHouse ASOF JOIN 发货成本](../labs/clickhouse-asof-shipment-cost/README.md)，核对刚生效的报价、未来调价、缺失和零价。

运费明细会收到更正、重复投递和迟到版本时，运行 [ClickHouse ReplacingMergeTree + chDB](../labs/clickhouse-versioned-shipments/README.md)，用同一批数据比较原始聚合、`FINAL` 和物理合并后的报表。

## 任务调度与补跑

订单创建后只需在付款截止时触发一次状态检查时，运行 [RocketMQ 订单定时消息实验](components/messaging.md#订单定时消息)，对比分别记录的发送、计划投递和消费时间。

仓库运营后台保存日报排程之前，运行 [cron-utils 运行时间预览](../labs/cron-utils-warehouse-schedule-preview/README.md)，核对 cron 方言、IANA 时区及变更夏令时时的 UTC。

Go 库存快照任务只保留周期性最新数据时，运行 [gocron 单实例模式](../labs/gocron-inventory-snapshot-singleton/README.md)，观察忙时跳过和任务结束后恢复计划。

Python 对账任务遇到积压时，运行 [APScheduler](../labs/apscheduler-reconciliation-coalescing/README.md)，对照只要当前快照和需要每期结果时的实际执行次数。

从 [Quartz](components/scheduling.md#quartz) 的触发器和错过触发策略开始，再看 [XXL-JOB](components/scheduling.md#xxl-job) 或 [PowerJob](components/scheduling.md#powerjob) 的执行器和失败重试。需要多个任务按依赖补数时，参考 [DolphinScheduler](components/scheduling.md#apache-dolphinscheduler) 的工作流。

如果每个应用副本都会触发同一个日报，运行 [Spring Scheduling + ShedLock + JDBC](../labs/shedlock-jdbc/README.md)，对照锁行和实际写入，观察 A 持锁时 B 跳过、A 结束后 B 新触发的结果。

如果定时对账与人工补跑可能同时运行，先做 [Quartz 同一 JobKey 并发限制实验](components/scheduling.md#按-jobkey-串行执行对账任务)，观察同一门店的补跑何时开始，以及另一家门店能否同时执行。

仓库周一至周五对账且遇停业日跳过时，运行 [Quartz CronTrigger + HolidayCalendar](../labs/quartz-holiday-calendar/README.md)，核对北京时间触发时刻、周末和停业日期。

如果关停期间可能错过门店日结，运行 [Spring Boot + Quartz JDBC 补跑](../labs/quartz-jdbc/README.md)。先检查重启后仍有原触发器，再核对补跑写入的门店和业务日期。

发货账单要按单据汇总费用时，运行 [JavaMoney + Moneta](../labs/javamoney-shipment-invoice-rounding/README.md)，核对逐行和整单舍入的金额差别，以及不同币种的加法校验。

整单优惠涉及按商品行退款时，运行 [Go decimal 分摊](../labs/go-decimal-invoice-discount/README.md)，核对尾差分给哪一条明细，并重排明细检查结果一致。

业务上传的 CSV 有可能换列或使用多行备注时，运行 [Commons CSV + Commons IO](../labs/commons-csv-shipment-import/README.md)，核对真实文件的表头、引号、换行和金额。

供应商货品清单用 HTML 提供时，运行 [jsoup 商品目录导入](../labs/jsoup-supplier-catalog/README.md)，核对哪些商品、价格和说明格式入库。

承运商清单为 XML 时，运行 [Woodstox + StAX](../labs/woodstox-shipment-manifest/README.md)，核对逐条解析、分批暂存和文件读完后才标记可用。

仓库需要把发货 CSV 压缩给对账系统时，运行 [Zstandard + Go 流式交付](../labs/zstd-warehouse-csv-export/README.md)，核对解压后的记录数和 SHA-256，并尝试验证截断文件。

把大批发货明细写成 XLSX 时，运行 [POI SXSSF 流式导出](../labs/apache-poi-shipment-export/README.md)，分别查看写入行窗口、正式工作簿的数据和关闭后磁盘临时文件。

不同仓库的发货汇总可独立运行时，运行 [Spring Batch 仓库分区](../labs/spring-batch-warehouse-partitions/README.md)，检查多个 worker 各自处理的仓库及无单仓库的零值结果。

文件导入中途失败后需要继续处理时，运行 [Spring Batch + H2](../labs/spring-batch-chunk-restart/README.md)，用同一导入编号重跑，核对已提交行、持久化检查点和续跑写入数。

接口登记发货任务后可能退出时，运行 [JobRunr + H2](../labs/jobrunr-persistent-shipment-job/README.md)，验证后来启动的 Worker 能用同一个 Job ID 完成持久化任务。

需要按内部域联邦 DNS 时，运行 [CoreDNS 条件转发](../labs/coredns-conditional-forwarding/README.md)，对照解析记录、权威 NXDOMAIN 和未配置域。

订单服务与仓库服务分别管理每分钟接单上限时，运行 [Nacos + Java 配置监听](../labs/nacos-order-config/README.md)，检查同名配置的两个分组，以及线上更新前后的业务判断。

需要按仓库独立执行发货日结时，运行 [ZooKeeper + Curator 仓库互斥](../labs/curator-warehouse-mutex/README.md)，核对两个客户端的锁路径和批次状态。

库存落在数据库时，运行 [Redisson + Valkey + JDBC 库存写入保护](../labs/redisson-fenced-inventory/README.md)，让先拿锁的 Worker 停到租约过期，然后核对数据库怎样拒绝它恢复后的写入。

库存状态通过 sidecar 访问时，运行 [Dapr + HTTP ETag](../labs/dapr-state-etag/README.md)，让两次读取拿到同一版本，再核对冲突和重新提交后的数量。

多副本共享日结执行资格时，运行 [etcd 租约选主实验](../labs/etcd-leader-election/README.md)，核对旧任务失去租约后何时接手，以及旧进程写入是否被拦截。

派单服务需在断线后重建 Worker 列表时，运行 [etcd Watch + Go 压缩恢复](../labs/etcd-watch-compaction/README.md)，核对修订号、全量替换和恢复后新增删除。

仓库商品库存存放在 Cassandra 时，运行 [最后一件库存轻量事务](../labs/cassandra-single-unit-lwt/README.md)，检查两个竞争买家的返回值、保存的赢家订单和旧版本重试。

发货任务以数据库行保存时，运行 [MySQL + JDBC 任务领取](../labs/mysql-skip-locked/README.md)。让一个事务持有行锁，核对其他连接可领取另一行，以及回滚后的接手。

发货服务副本增多、需要控制 PostgreSQL 后端连接数时，运行 [PgBouncer + PostgreSQL](../labs/pgbouncer-transaction-pool/README.md)，观察事务持有后端时的排队，以及提交后同一后端怎样服务下一条连接。

发货服务使用 MySQL 时，运行 [ProxySQL + MySQL](../labs/proxysql-mysql-multiplexing/README.md)，用连接池统计和 `CONNECTION_ID()` 核对多个客户端何时可以复用同一条后端连接。

门店按日期查发货流水变慢时，运行 [MySQL 复合索引与执行计划](../labs/mysql-shipment-index/README.md)，比较索引前后访问节点的实际行数，确认查询结果一致。

承运商再次提交已有运单的运费时，运行 [MySQL 运单回调补写](../labs/mysql-callback-upsert/README.md)，核对两种写入方式对原主键、人工备注、审计记录和已有签收单的影响。

物流回调在一个 JSON 数组中携带多种费用时，运行 [MySQL JSON_TABLE 发货费用](../labs/mysql-json-table-shipment-fees/README.md)，核对逐项拆分、金额合计和待人工确认的单据。

订单按 ID 分表时，运行 [ShardingSphere-JDBC + MySQL](../labs/shardingsphere-mysql-orders/README.md)，对照分片中的实际数据与查询日志，检查只按状态筛选会访问哪些分表。

发货工作者需要在待办提交后尽快开始处理时，运行 [PostgreSQL LISTEN/NOTIFY + JDBC](../labs/postgres-listen-notify/README.md)，核对通知时机以及工作者启动后如何补扫待办。

工作流调用的外部接口可能写入成功、响应却失败时，运行 [Temporal + Go](../labs/temporal-activity-retry/README.md)，同时核对 Activity 尝试次数与实际写入数。

发货流程需要等待外部审批时，运行 [Temporal + Java Signal](../labs/temporal-shipment-approval-signal/README.md)，用 Query 检查其他单号的 Signal 是否让流程继续等待。

宿主希望把仓库报价规则作为 Wasm 模块加载时，运行 [Wasmtime + Python](../labs/wasmtime-shipment-rule/README.md)，核对模块复用与每次调用的资源额度。

运营需要配置快送资格条件时，运行 [CEL Java 履约规则](../labs/cel-java-shipment-routing/README.md)，观察同一编译结果对不同订单的判断，以及无效配置何时被拦住。

发货和自提需要共用校验、分别推进业务动作时，运行 [LiteFlow + Java](../labs/liteflow-shipment-routing/README.md)，核对快递、自提和拒绝的实际规则轨迹。

选一个按业务日期执行的测试对账任务，先让其中一批失败，再用相同业务日期补跑。核对失败批次能恢复、已完成批次的业务结果只生效一次，并保留任务参数、批次范围和执行日志。

## 数据同步与恢复

本地追加文件需要经过 Kafka 传给下游时，运行 [Kafka Connect FileStream + Kafka](../labs/kafka-connect-filestream/README.md)，对照 Worker 重启前后的输出行数、Source 文件位置和 Sink 消费位点。

先走一遍 [SQL 数据同步](components/data-pipelines.md#sql-数据同步)的全量、增量和校验步骤。需要把变更送入事件流时，阅读 [Debezium](components/data-pipelines.md#debezium) 与 [Kafka Connect](components/data-pipelines.md#apache-kafka-connect)。需要同步或转换数据时，可沿 [Flink CDC](components/data-pipelines.md#flink-cdc) 的 Pipeline 接入步骤练习。

发货状态和待投递消息需要一起提交时，运行 [PostgreSQL 事务 Outbox + Debezium](../labs/debezium-postgres-outbox/README.md)，核对回滚后两表均无记录，以及提交后下游收到的订单键和事件 ID。

事件经 Camel 路由写入历史表时，运行 [Camel + JDBC 事件去重](../labs/camel-jdbc-event-dedup/README.md)，切换到新的 Context 后核对同一订单的重复旧事件和新状态。

订单状态来自 MongoDB 时，运行 [MongoDB Change Stream + PyMongo](../labs/mongodb-change-stream-resume/README.md)，在两次独立的消费进程之间继续写入，核对恢复令牌与发货投影。

在测试表完成首次全量后，各做一次插入、更新和删除。记录连接器位点，暂停任务并产生新变更，再恢复任务。核对源表和目标表的主键集合、关键字段和删除结果，并观察积压是否回落。行数可以先用来筛查差异，再按主键定位不一致。

数据湖要按运单号接收新数据、重复批次和晚到版本时，运行 [Delta Lake + PyArrow MERGE](../labs/delta-rs-shipment-merge/README.md)，核对更新、插入和事务版本。

发货结账要保留历史口径并继续接收修正时，运行 [Iceberg + PyIceberg 快照复算](../labs/iceberg-shipment-snapshots/README.md)，比较结账与最新快照的金额、订单范围和快照标签。

Java 服务批量导入库存时，运行 [MyBatis-Plus 批量事务](../labs/mybatis-plus-batch-stock-import/README.md)，核对两次 flush、独立 JDBC 读结果和重复 SKU 导致的回滚。

员工共用同一个 Mapper 但仓库授权不同，运行 [MyBatis-Plus 数据权限](../labs/mybatis-plus-warehouse-row-permission/README.md)，复查联表条件和上下文缺失时的数据库结果。

发货列表要一次查询返回主单和明细时，运行 [jOOQ MULTISET + H2](../labs/jooq-shipment-multiset/README.md)，核对明细顺序、重复和空集合。

仓库系统要查库存实体以前的已提交数量时，运行 [Hibernate Envers + H2](../labs/envers-stock-history/README.md)，比较当前库存、历史修订及回滚后的结果。

发货单及明细已映射为 Hibernate 实体时，运行 [Hibernate ORM + H2](../labs/hibernate-shipment-fetch-plan/README.md)，对照默认延迟加载和查询内显式抓取的 SQL 次数与结果。

一笔业务需要两个 DAO 共同写入时，运行 [Jdbi SQL Object + H2](../labs/jdbi-order-transaction/README.md)，对照同一事务 Handle 和分别调用两个 DAO 时审计失败后的订单状态。

运费报表按批接收更正与重放时，运行 [dbt Core + DuckDB 增量模型](../labs/dbt-duckdb-shipment-revisions/README.md)，核对每次构建后保留的运单修订和金额。

SQLite 发货日报要移到 DuckDB 时，运行 [SQLGlot 方言转换](../labs/sqlglot-shipment-report/README.md)，核对改写的日期函数及两个引擎的实际输出。

报表要同时读取改版前后的订单导出时，运行 [DuckDB + Parquet 结构合并](../labs/duckdb-parquet-schema/README.md)，交换文件的读取顺序并核对金额与优惠覆盖。

Python 导出进程要把分批记录交给 SQL 报表时，运行 [Apache Arrow + DuckDB 发货流](../labs/arrow-duckdb-shipment-stream/README.md)，核对各仓发货号和十进制金额。

运费报表需要关联仓库档案时，运行 [Polars 多对一连接校验](../labs/polars-shipment-join-cardinality/README.md)，核对原费用金额、缺档案记录和重复档案。

物流财务要按北京时间周一汇总各仓运费时，运行 [Polars + Python 发货周报](../labs/polars-shipment-weekly/README.md)，核对跨日记录归属、半开时间区间和实际 CSV 扫描计划。

自定义数据源需要接入 SQL 查询时，运行 [Apache Calcite 发货过滤下推](../labs/calcite-shipment-filter-pushdown/README.md)，核对可下推与必须保留的原条件对应的 JDBC 结果。

发货事件的上报顺序与发生顺序不一致时，运行 [QuestDB + HTTP ILP](../labs/questdb-shipment-event-time/README.md)，核对真实可见的到达顺序和事件时间分钟报表。

用响应式服务创建订单并预留库存时，运行 [Spring R2DBC + H2](../labs/spring-r2dbc-stock-transaction/README.md)，比较拒绝信号在事务边界内外处理时的数据库结果。

在本机做多查询报表时，运行 [SQLite + JDBC 快照实验](../labs/sqlite-wal-snapshot/README.md)。保持报表事务打开，再让另一连接提交发货，核对事务内外看到的金额。

单机发货服务要演练数据库恢复时，运行 [Litestream + SQLite](../labs/litestream-sqlite-restore/README.md)，分两次复制，移开原库后核对最近已同步的订单状态。

Python 发货服务要检测缓存的库存对象是否过期时，运行 [SQLAlchemy version_id_col](../labs/sqlalchemy-stock-version/README.md)，核对读到旧值、拒绝旧提交和重新读取后的更新。

Node.js 发货服务在 SQLite 中预留库存时，运行 [Drizzle ORM 库存和审计](../labs/drizzle-sqlite-inventory-audit/README.md)，核对扣减、避免超卖的条件和审计冲突时的回滚结果。

仓库节点重启后需要重复使用仍有效的报价时，运行 [Badger + Go TTL](../labs/badger-carrier-quote-ttl/README.md)，核对短、长报价与长期基础数据。

Go 服务要按租户扫描本地发货记录时，运行 [bbolt + Go 快照续读](../labs/bbolt-tenant-shipment-scan/README.md)，核对写入提交后原读事务和新读事务各自看见哪些记录。

单分区发货看板要在本机保存累计值及消费进度时，运行 [RocksDB + Java 位点实验](../labs/rocksdb-shipment-checkpoint/README.md)，核对重新打开库后的两个键与事件重放结果。

仓配页面要查询直达和可中转线路时，运行 [TinkerGraph + Gremlin](../labs/tinkergraph-warehouse-lanes/README.md)，核对线路启用状态、方向和最大跳数。

通过 SFTP 交付对账文件时，运行 [Apache MINA SSHD + SFTP](../labs/sftp-staged-upload/README.md)，核对主机密钥、最终文件出现的时机和文件内容。

通过 S3 上传较大的对账文件时，运行 [SeaweedFS + AWS SDK 分段上传](../labs/seaweedfs-s3-multipart/README.md)，对照完成与取消，核对分段列表和完整对象内容。

下载仓库报表中断时，运行 [Go HTTP Range + If-Range](../labs/go-http-range-report-download/README.md)，核对同版只传剩余字节、报表重算后返回完整新版本，以及超限偏移。

同名对账文件会在重新结算时覆盖时，运行 [Restic 文件快照](../labs/restic-shipment-report-restore/README.md)，分别恢复历史版本和最新版本，并核对源文件。

物流账单是有文本层的固定版式 PDF 时，运行 [Apache PDFBox 运费发票](../labs/pdfbox-freight-invoice/README.md)，观察文字顺序、金额精度和重复字段拒绝。

后台需要在同一个表单里接收仓区和发货 CSV 时，运行 [Jetty + Jakarta Servlet](../labs/jetty-shipment-multipart/README.md)，核对文件边界、超限拒绝和后续正常上传。

附件转存到对象存储前需要核对内容格式时，运行 [Apache Tika 发货凭证](../labs/tika-upload-content-type/README.md)，比较文件后缀、实际 MIME 和原始输入流。

仓库用 HTTP 通知其他服务包裹状态时，运行 [CloudEvents Go SDK](../labs/cloudevents-http-parcel/README.md)，比较 structured 与 binary 的报文，同时核对事件 ID 校验。

多个发货事件类型共用一个 Topic 时，运行 [Jackson 3 Java 事件映射](../labs/jackson-shipment-event-types/README.md)，核对生产端写出事件名和消费端按名称取得不同字段。

发货消息流要继续处理好数据并留存坏数据时，运行 [Redpanda Connect + Bloblang](../labs/redpanda-connect-shipment-quarantine/README.md)，核对两个输出及不同输入错误。

多个承运商的状态回调要进入同一发货流程时，运行 [JSONata + Node.js](../labs/jsonata-carrier-webhook/README.md)，核对状态映射、UTC 时间和无效数据的报错。

订单事件先按自身内容校验时，运行 [NetworkNT + JSON Schema](../labs/json-schema-order-validation/README.md)，比较自提与配送的字段要求，核对哪些消息进入发布回调。

库存系统接收字段顺序不同但业务内容相同的 CBOR 时，运行 [Go CBOR + SHA-256](../labs/cbor-stock-fingerprint/README.md)，对照原报文、确定性重编码和指纹。

发货费用事件需要保留精确小数和冲减符号时，运行 [Apache Avro decimal](../labs/avro-shipment-fee-decimal/README.md)，对照正常往返和超出小数位限制的写入。

向已有订单事件增加字段时，运行 [Apicurio Registry + Avro](../labs/apicurio-avro-compatibility/README.md)，对照新增字段带默认值和缺少默认值时的注册结果。

## 服务保护与灰度

同机发货信号消费放缓时，运行 [Aeron IPC 背压](../labs/aeron-ipc-back-pressure/README.md)，暂停订阅轮询，随后核对恢复前后的发布位置和接收顺序。

Netty 服务端要将已拆分的帧交给异步工作线程时，运行 [ByteBuf 引用计数](../labs/netty-retained-frame-worker/README.md)，核对线程交接、读取和拒绝时的引用释放。

发货扫描终端通过 TCP 长连接发送事件时，运行 [Netty 长度字段分帧](../labs/netty-length-field-framing/README.md)，检查半包、合并传输和消息大小上限。

HTTP 报表要等待阻塞 I/O 时，运行 [Undertow + XNIO Worker](../labs/undertow-report-dispatch/README.md)，检查唯一 I/O 线程在报表等待期间是否仍能响应。

验证 Java 虚拟线程 HTTP 服务时，运行 [Helidon SE + Java 21](../labs/helidon-virtual-shipment-requests/README.md)，观察在承运商调用等待期间的状态请求以及两个处理器的线程类型。

结算接口要并行请求仓库报价并保留权重排序时，运行 [Project Reactor 报价顺序](../labs/reactor-warehouse-quote-order/README.md)，核对更早完成的响应何时对下游可见。

订单页面的 WebSocket 后端准备下线时，运行 [NGINX + Netty WebSocket](../labs/nginx-netty-websocket/README.md)，检查摘除后新连接的去向，以及旧连接是否还能收发。

仓库导出页刷新速度跟不上进度事件时，运行 [RxJava Flowable 最新进度](../labs/rxjava-latest-export-progress/README.md)，核对每个订阅的请求配额、保留的最后进度与取消行为。

仓库导出的页面需要在断线后继续接收进度时，运行 [Spring WebFlux SSE](../labs/webflux-export-progress-sse/README.md)，核对带游标重连时的补发和后续实时事件。

订单 API 准备升级 JSON 字段时，运行 [Spring MVC + Spring Boot 4 版本实验](../labs/spring-mvc-api-version/README.md)，核对缺省版本、显式新版本和异常版本的 HTTP 结果。

同一进程的多个工作者可能同时给一张运单预留箱位时，运行 [Apache Pekko Typed Actor](../labs/pekko-shipment-reservation/README.md)，核对余量、并发结果和停止单张运单的 Actor 后的行为。

Java 发货模块准备把层间约束加入测试时，运行 [ArchUnit + JUnit](../labs/archunit-shipment-layering/README.md)，检查正常查询和应用层直接调用存储实现时的断言。

Java 通知服务需要从运单对象生成 HTML 邮件时，运行 [jte 发货模板](../labs/jte-shipment-email/README.md)，检查模板在构建时生成，以及运单号、包裹数和收件人的渲染。

HTTP PATCH 需要区分保留备注、清空备注及替换通知渠道时，运行 [Parsson + JSON Merge Patch](../labs/parsson-shipment-merge-patch/README.md)，按三种请求核对合并后的运单。

仓库后台需要对中文名称按拼音分页时，运行 [ICU4J + Java](../labs/icu4j-warehouse-pinyin/README.md)，核对同名项与输入顺序变化时的分页结果。

发货服务要按履约方式执行不同 Java 策略时，运行 [Guice MapBinder](../labs/guice-fulfillment-mapbinder/README.md)，核对两种策略的下一站与重复注册的启动诊断。

Java 服务要将部分字段更新到已有运单对象时，运行 [MapStruct 运单 PATCH](../labs/mapstruct-shipment-patch/README.md)，对照显式允许字段和保留的原始业务信息。

同一 DTO 同时用于创建和部分修改时，运行 [Hibernate Validator 运单分组](../labs/hibernate-validator-shipment-request/README.md)，核对必填规则、部分修改和嵌套地址错误路径。

Go 配送报价要求多个仓库结果齐全时，运行 [errgroup 并行报价](../labs/go-errgroup-warehouse-cancel/README.md)，核对上游 503 时另一条真实 HTTP 请求的取消。

两家承运商共享 Java HTTP 客户端时，运行 [Apache HttpClient 5 按路由连接池](../labs/httpclient5-carrier-route-pool/README.md)，对照一个路由的连接申请开始排队和另一个路由的真实响应。

Java 对账程序需要边收边写报表时，运行 [Retrofit + OkHttp](../labs/retrofit-shipment-streaming/README.md)，核对首段写入和完整文件摘要。

Java 商品服务反复读取可缓存的 HTTP 响应时，运行 [OkHttp + ETag](../labs/okhttp-product-cache-revalidation/README.md)，对照条件请求、价格未变时的 304 和改价后的返回值。

Java 服务需要调用承运商HTTP接口时，运行 [Spring HTTP Service Client](../labs/spring-http-service-client-shipment/README.md)，对照实际请求、正常 JSON 结果和错误映射。

GraphQL 订单列表需要关联仓库时，运行 [Spring for GraphQL + H2](../labs/spring-graphql-batch-orders/README.md)，对照请求的字段、返回的数据和真实数据库查询次数。

订单事件的 Protobuf 定义准备变更时，运行 [Buf CLI + Protocol Buffers](../labs/buf-protobuf-breaking/README.md)，对照新增字段、改类型和改名在不同兼容性规则下的结果。

已有 OpenAPI 契约并需要把调用接入 Java 服务时，运行 [OpenAPI Generator + Maven](../labs/openapi-generator-shipment-client/README.md)，核对生成、编译及实际 HTTP 调用。

HTTP 接口先约定契约再开发时，运行 [TypeSpec + OpenAPI](../labs/typespec-shipment-openapi/README.md)，编译源定义并使用实际 OpenAPI JSON 检查参数与响应。

Python API 需要长期调用仓库查询接口时，运行 [FastAPI + HTTPX](../labs/fastapi-httpx-lifespan/README.md)，检查同一工作进程的上游连接复用、503 映射和停机释放。

Node.js 路由需要在运行时验证运单格式并按约定返回字段时，运行 [Fastify 请求与响应 Schema](../labs/fastify-shipment-response-schema/README.md)，核对三个真实 HTTP 状态与响应 JSON。

发布流水线需要按候选接口的响应决定是否继续时，运行 [Grafana k6 + HTTP 库存 API](../labs/k6-http-release-gate/README.md)，核对错误率、业务检查通过率和进程退出码。

运维命令需要明确指定仓区范围时，运行 [Picocli 对账命令](../labs/picocli-shipment-reconciliation-scope/README.md)，核对合法参数的计划和非法组合的退出状态。

仓库出入库报表共用同一个输入时，运行 [Go Task + Taskfile](../labs/taskfile-warehouse-reports/README.md)，核对一次校验、两份汇总和清单。

基础设施代码需要更改资源地址时，运行 [OpenTofu moved](../labs/opentofu-warehouse-resource-move/README.md)，核对计划差异和应用后的本地状态。

扩容前需要同时校验数据库连接池和副本数量时，运行 [CUE 数据库连接预算](../labs/cue-database-budget/README.md)，用三份配置对照通过、超额以及刚好等于上限的情况。

发布前要确认环境覆盖参数合法时，运行 [Helm Schema 实验](../labs/helm-values-schema/README.md)。用本地渲染核对副本数和 Service 端口，并确认参数拼错或越界时 Helm 会报错。

Java 服务需要在 CI 中构建并导出镜像时，运行 [Jib Maven + OCI](../labs/jib-java-layered-tar/README.md)，比较相同输入和仅改 Java 源码时的类层、依赖层及镜像摘要。

发布前需要归档并比较依赖清单时，运行 [Syft 软件物料清单](../labs/syft-service-sbom/README.md)，核对运行与开发依赖的范围和升级差异。

交付文件需要在下载后核对来源和内容时，运行 [Cosign + SHA-256 发布清单](../labs/cosign-release-manifest/README.md)，分别观察摘要变化和签名验证失败。

Python Worker 要让 CI 与部署沿用同一依赖锁时，运行 [uv + HTTPX + pytest](../labs/uv-warehouse-dependency-groups/README.md)，核对两个独立环境和依赖约束修改后的锁文件检查。

Java 项目准备升级公共依赖时，运行 [Maven Enforcer 依赖收敛验证](../labs/maven-enforcer-dependency-convergence/README.md)，观察直接依赖与传递路径冲突时，构建报告会指出的位置。

Go 盘点任务为每次运行启动 Worker 时，运行 [goleak + Go Context](../labs/goleak-stock-worker-shutdown/README.md)，核对漏收尾的 goroutine 栈和正常退出后的检测结果。

库存服务准备升级预占和发货逻辑时，运行 [Hypothesis + unittest 状态机](../labs/hypothesis-stock-state-machine/README.md)，核对每次操作后的库存总量和取消多退时的失败序列。

发布流水线需要检查 Kubernetes Service 是否能选到本次清单里的 Deployment 时，运行 [Conftest + Rego](../labs/conftest-service-deployment-selector/README.md)，核对跨文件和跨命名空间的规则结果。

共用 Kubernetes YAML 并按环境修改发布配置时，运行 [Kustomize + kubeconform 实验](../labs/kustomize-overlays/README.md)。渲染预发和生产 overlay，核对副本数和镜像标签，再用 Schema 拦截错误字段。

Java 报价服务想让每家承运商拥有各自的费用配置时，运行 [Micronaut 命名配置](../labs/micronaut-carrier-quote-config/README.md)，检查独立客户端、默认费率和缺失配置的异常。

Go Worker 需要在本地配置文件替换后调整批次时，运行 [fsnotify 配置热加载](../labs/fsnotify-worker-config-reload/README.md)，核对事件触发重读、错误值和恢复。

多个仓区的 Java 发货 Worker 需要共享默认参数时，运行 [Commons Configuration + Java](../labs/commons-configuration-warehouse-overrides/README.md)，核对覆盖顺序、跨文件变量和错误值。

Python 发货 Worker 在本地和容器里使用不同队列或参数时，运行 [Pydantic Settings](../labs/pydantic-settings-shipment-worker/README.md)，分别核对 dotenv、部署变量和挂载凭据。

两个版本的业务逻辑可以在同一个应用进程里共存时，运行 [OpenFeature + flagd](../labs/openfeature-flagd/README.md)。对照不同门店的求值原因，并核对规则缺失时的默认值。

SQLite 版本迁移含新增列和已有运单回填时，运行 [Goose + SQLite](../labs/goose-shipment-migration/README.md)，对照迁移失败后的结构、业务行和版本记录，再验证修正后重跑。

发货服务的本地演示环境需要样例数据时，运行 [Liquibase `@demo` + H2](../labs/liquibase-demo-context/README.md)，核对默认建表、显式选择和重复部署结果。

发货报表主要变更视图定义时，运行 [Flyway 可重复迁移](../labs/flyway-repeatable-report-view/README.md)，分别核对脚本不变、更新视图和再次运行时的行为。

新版应用依赖订单表新增字段时，运行 [Spring Boot + Flyway 启动迁移](../labs/flyway/README.md)，核对历史数据在应用就绪时可读、重启不重复执行，以及修改已执行脚本会阻止启动。

先用 [Sentinel](components/service-tools.md#sentinel) 或 [Resilience4j](components/service-tools.md#resilience4j) 练习限流、熔断或调用隔离。发布时用 [Kubernetes 探针](components/release-tools.md#kubernetes-probes)观察实例何时可接流量，再参考[全链路灰度的逐跳验证](components/traffic-routing.md#逐跳验证)和 [Argo Rollouts](components/release-tools.md#argo-rollouts) 设置观察窗口。

库存 HTTP 接口已收到请求却迟迟不返回时，运行 [Toxiproxy + Java HttpClient](../labs/toxiproxy-http-timeout/README.md)，验证客户端请求超时、实际调用次数和移除网络延迟后的恢复。

需要给同一报价服务中的门店分配独立额度时，运行 [Bucket4j + Java HTTP](../labs/bucket4j-http-quota/README.md)，核对突发请求、429 的等待提示和令牌补发。

发货 JDBC 事务遇到明确的暂时异常时，运行 [Spring Framework 事务重试](../labs/spring-transactional-shipment-retry/README.md)，对照业务异常、暂时恢复和重试耗尽后的数据库状态。

报价接口慢时需要限制同时在途的请求数，可以运行 [Spring Framework 并发限制](../labs/spring-concurrency-limit/README.md)，比较代理前的拒绝和供应商实际收到的调用。

调试承运商运单接口的重试时，运行 [WireMock + Java HttpClient](../labs/wiremock-shipment-retry/README.md)，核对请求次数、错误处理以及每次请求携带的幂等键。

测试承运商查询接口的多种运单时，运行 [WireMock 运单响应模板](../labs/wiremock-shipment-response-template/README.md)，核对同一规则生成不同 JSON，以及重复查询参数的拒绝结果。

异步面单创建需要端到端核对最终状态时，运行 [Awaitility + JUnit](../labs/awaitility-shipment-eventually/README.md)，核对就绪与明确拒绝时的测试结果。

Go 询价 Worker 需要给承运商限额预约并撤销过期任务时，运行 [Go x/time/rate](../labs/go-rate-carrier-reservations/README.md)，对照后续等待和预约归还。

询价接口需要决定超时预算覆盖整次调用还是每次尝试时，运行 [Failsafe Timeout + RetryPolicy](../labs/failsafe-carrier-time-budget/README.md)，对照两种排列的中断、重试和报价结果。

库存 HTTP 接口出现 503 时，运行 [Resilience4j 库存实验](../labs/resilience4j-inventory/README.md)，核对有限重试、熔断打开时的下游请求数和半开恢复。

报价客户端使用阻塞式调用并需要限制积压时，运行 [Resilience4j ThreadPoolBulkhead](../labs/resilience4j-thread-pool-shipments/README.md)，核对工作线程、等待任务与队列饱和后的拒绝。

一家承运商变慢且其他报价仍需返回时，运行 [Resilience4j + Java 按承运商隔离](../labs/resilience4j-shipping-bulkheads/README.md)，观察单个应用内的拒绝、另一承运商的应答和失败后的许可归还。

发货入口要随必需仓库接口的状态决定能否接流量时，运行 [Actuator 自定义 readiness](../labs/actuator-warehouse-readiness/README.md)，核对库存故障和恢复时两个 HTTP 探针的结果。

Servlet 应用准备下线时，运行 [Actuator + Tomcat 请求排空](../labs/spring-boot-shipment-drain/README.md)，在一个在途请求期间核对就绪拒收、存活以及停止接收新连接。

已有 HTTP 状态页的 Java 服务需要新增 gRPC 查询时，运行 [Armeria 同端口 HTTP 与 gRPC](../labs/armeria-http-grpc-shipment/README.md)，核对两种客户端访问同一监听地址的结果。

内部助手要读取仓库库存时，运行 [MCP Java SDK + Tomcat](../labs/mcp-java-warehouse-stock/README.md)，用两个客户端核对工具发现、库存值和工具错误。

本地 gRPC 服务需要验证 Endpoint 的定义和实际返回时，运行 [Reflection + grpcurl](../labs/grpc-shipment-reflection/README.md)，核对 `list`、`describe` 和运单状态应答。

对 gRPC 后端重启期间允许等待的读请求，运行 [gRPC Java Wait-for-Ready](../labs/grpc-wait-for-ready/README.md)，核对默认立即失败、恢复后返回，以及未恢复时达到截止时间。

Java 服务需要先验证 Dubbo Triple 连通时，运行 [Dubbo Triple 运费直连](../labs/dubbo-triple-shipment-quote/README.md)，核对两个实际 RPC 响应和关闭后端口。

gRPC 流消费端需要按本地处理能力安排接收时，运行 [Java gRPC 发货流控](../labs/grpc-shipment-stream-flow/README.md)，比较手动请求之间的回调和最终完成。

应用通过 gRPC 提供库存查询时，运行 [gRPC Java + grpc_health_probe](../labs/grpc-health-probe/README.md)，核对依赖未就绪时存活和就绪探针的差别，再按文档设置 Kubernetes 容器探针。

发货服务同时运行稳定版与灰度版时，运行 [Envoy 加权灰度](../labs/envoy-shipment-canary/README.md)，核对内部验收固定路由、普通请求的权重和上游实际收到的请求头。

多个商户共用出口 IP 调用同一服务时，运行 [HAProxy 商户限流](../labs/haproxy-merchant-rate/README.md)，核对认证商户、客户端填写的头、上游请求和限流恢复。

发货和退货需要共用外部入口时，运行 [Traefik 路径分流](../labs/traefik-shipment-route/README.md)，核对精确路径、子路径、原前缀头和未匹配响应。

需要让 HTTP 入口根据就绪状态在主备实例间切换时，运行 [Caddy 主动健康检查](../labs/caddy-active-health/README.md)，对照后端探针状态和代理实际选择的实例。

本地 HTTP 服务需要 HTTPS 测试入口时，运行 [Caddy + Python](../labs/caddy-tls-proxy/README.md)，验证连接使用的 CA、代理传递的协议和路径匹配。

让测试下游固定增加延迟，记录正常、保护触发和恢复三个阶段的延迟、错误和调用次数。发出有灰度标记和无灰度标记的请求，逐跳核对实例版本。让灰度版本出现可控错误，确认中止发布后流量回到稳定版本。

如果运单接口需要按角色和仓库授予访问权限，运行 [OPA + Python 网关](../labs/opa-shipment-authorization/README.md)，用同仓库、跨仓库和决策不可用的请求核对放行与拒绝。

员工通过团队获得读写权限时，运行 [SpiceDB 仓库授权](../labs/spicedb-warehouse-permissions/README.md)，核对直接撤销一条团队关系后的权限变化和其他成员的访问。

应用层在写入发货前要同时检查仓库和员工权限时，运行 [Spring Security 方法授权](../labs/spring-security-warehouse-method/README.md)，通过 Spring 代理验证可以操作和被拒绝的场景。

Python 发货写入用 Psycopg 批量发送时，运行 [Psycopg 3 Pipeline](../labs/psycopg-pipeline-shipment-batches/README.md)，通过独立连接核对失败批次回滚和同步后的写入。

数据库层按商家限制订单读写时，运行 [PostgreSQL RLS](../labs/postgresql-rls-store-orders/README.md)，以两个普通角色复读订单，核对漏写查询条件时的实际范围。

发货看板只需临时读取 PostgreSQL 时，运行 [OpenBao + PostgreSQL 短期凭据](../labs/openbao-postgres-credentials/README.md)，核对应用令牌、数据库角色和租约的分工，以及连接池切换要处理的旧连接。

## 指标、日志与链路

需要知道 Java 应用里的发货查询执行了几次、哪类超过慢查询阈值时，运行 [Druid + MySQL](../labs/druid-mysql-stat/README.md)，核对业务记录、SQL 模板与连接池统计。

排查数据库写入后在另一次借用中不可见时，运行 [HikariCP + H2 事务清理](../labs/hikaricp-transaction-cleanup/README.md)，核对关闭未提交连接、自动提交恢复和显式提交。

HikariCP 需要观察连接池等待时，运行 [HikariCP + Micrometer 指标](../labs/hikaricp-prometheus-pool-metrics/README.md)，对照真实 JDBC 排队和归还后的 Prometheus 数据。

Go 服务要试采集原生延迟直方图时，运行 [Prometheus Go Client](../labs/prometheus-go-native-quote-histogram/README.md)，检查经典累计计数和原生稀疏桶实际通过 HTTP 导出时的格式。

发货应用已用 StatsD 上报计数时，运行 [Telegraf + StatsD](../labs/telegraf-statsd-warehouse-counts/README.md)，核对两次输出间东仓累加和西仓计数。

仓库对账是很快退出的批处理时，运行 [Prometheus Pushgateway](../labs/prometheus-pushgateway-warehouse-batch/README.md)，核对同一仓的结果覆盖和停用后分组的清理。

需要从应用外观察就绪端点时，运行 [Prometheus + Blackbox Exporter](../labs/prometheus-blackbox-http/README.md)，对照三种状态下的 `up`、`probe_success` 和 HTTP 状态码。

发货量看板汇总多个实例时，运行 [VictoriaMetrics + MetricsQL](../labs/victoriametrics-shipment-counter/README.md)，通过固定样本验证计数器重置、按仓分组和环境过滤。

告警上线前，先运行 [Prometheus 告警规则实验](../labs/prometheus-rules/README.md)，用固定样本核对短暂故障不触发、持续故障触发、恢复解除，以及等待时间重置。再运行 [Prometheus + Alertmanager 实验](../labs/alertmanager-webhook/README.md)，核对两个实例的故障和恢复是否分别合成一条 Webhook 通知。

如果 Java 堆栈在下游被拆成多条日志，先用 [Fluent Bit 多行日志实验](../labs/fluent-bit-java-multiline/README.md) 核对事件边界。再跑 [Fluent Bit + Loki](../labs/fluent-bit-java-multiline/README.md#搭配-loki-集中检索完整堆栈)，按服务和错误正文查回一条完整的订单异常。

需要控制发送给接收端的日志字段时，运行 [Vector + HTTP](../labs/vector-log-routing/README.md)，核对允许字段和拒绝原因。

应用日志从文件实时追加时，运行 [Grafana Alloy 发货日志](../labs/grafana-alloy-shipment-logs/README.md)，用 Loki 格式的接收端核对实际到达的两条日志与服务、仓库标签。

用 [Prometheus](components/service-tools.md#prometheus) 找出错误率或延迟变化的时间段，用 [OpenTelemetry](components/service-tools.md#opentelemetry) 和 [Tempo](components/observability-tools.md#grafana-tempo) 定位耗时的调用，再用 [Loki](components/distributed-logging.md#grafana-loki) 按时间和服务筛选日志，并用 Trace ID 核对同一次请求。

Go 报价服务需要限制重复超时日志量时，运行 [Zap 结构化日志采样](../labs/zap-carrier-log-sampling/README.md)，核对采样组、已写出的仓库字段和时间窗口重置。

日志写入变慢并且发货服务要核对日志保留策略时，运行 [Logback AsyncAppender](../labs/logback-async-overload/README.md)，观察队列快满时的 INFO、WARN 和恢复后的写入顺序。

同一请求把部分工作放进线程池时，运行 [Micrometer Context Propagation + Logback](../labs/micrometer-mdc-executor/README.md)，核对成功、异常和随后独立任务的异步日志编号。

当 Java 请求延迟与线程锁等待有关时，运行 [JDK Flight Recorder 锁竞争](../labs/jfr-shipment-lock/README.md)，打印一段真实录制并对照等待者、上一持有者和栈顶方法。

发货指标需要约束仓库标签的数量时，运行 [Micrometer + Prometheus 标签上限](../labs/micrometer-prometheus-tag-budget/README.md)，核对拒绝新增序列、现有值正常计数和抓取结果。

查看最近几秒的装箱批次件数时，运行 [Dropwizard Metrics 滚动分布](../labs/dropwizard-rolling-packing-metrics/README.md)，分别核对窗口样本、中位数和累计批次。

先用 [Micrometer Timer + Actuator + Prometheus](../labs/micrometer-actuator-timer/README.md) 实测业务请求如何进入累计耗时桶，再用查询确定慢的是通过请求还是拒绝请求。

追踪写入量高且需要保留失败请求时，运行 [OpenTelemetry Collector 尾采样](../labs/otel-tail-sampling-errors/README.md)，核对独立 OTLP 请求中的父子跨度、采样计数与导出结果。

指标上报端是逐周期增量而下游读累计时，运行 [OpenTelemetry Collector 增量转累计](../labs/otel-delta-to-cumulative/README.md)，核对真实 OTLP 输出的值、起止时间和维度。

消费者把多条发货消息作为一批时，运行 [OpenTelemetry Span Links](../labs/otel-shipment-batch-span-links/README.md)，核对处理批次如何关联不同的生产链路。

运行 [OpenTelemetry Java + JDK HTTP](../labs/otel-java-http-propagation/README.md)，核对真实库存请求怎样把两侧 span 连成一条 trace。随后运行 [OpenTelemetry Collector + Tempo](../labs/otel-collector-tempo/README.md)，用两条模拟 span 核对 OTLP 转发及 Trace ID 查询。

先确认应用日志包含 Trace ID，再给测试下游的一条调用加延迟。观察指标变化，找出变慢的 span，并关联调用两端的日志。若请求经过消息队列，也核对生产端到消费端的追踪上下文是否成功传递。

[查看完整组件目录](components/README.md)
