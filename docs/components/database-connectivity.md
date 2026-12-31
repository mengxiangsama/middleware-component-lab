# 数据库连接与 JDBC

## HikariCP

HikariCP 是 JVM 内的 JDBC 连接池。应用向同一个 `DataSource` 借取连接，执行查询或提交事务后关闭 JDBC 句柄，把连接归还池中。连接复用可以减少建连开销，池上限控制同时占用数据库的连接数。

- **最小接入**。在 JDBC 项目中声明 `com.zaxxer:HikariCP` 和目标数据库的 JDBC 驱动，创建一个 `HikariDataSource`。设置 JDBC URL、认证、`maximumPoolSize` 和 `connectionTimeout`。Spring Boot 项目使用自动配置时，通过 `spring.datasource.hikari` 设置连接池参数。[HikariCP 配置](https://github.com/brettwooldridge/HikariCP#frequently-used) · [Spring Boot 数据源](https://docs.spring.io/spring-boot/3.5/reference/data/sql.html)
- **定位连接耗尽**。若活跃数触到上限、空闲数降到零，并且出现排队或获取连接超时，检查事务持有时间、慢查询和连接归还情况。获取连接的超时由连接池控制，SQL 的执行耗时和锁等待由 JDBC 驱动及数据库的配置约束。[连接池统计](https://github.com/brettwooldridge/HikariCP/wiki/MBean-(JMX)-Monitoring-and-Management)
- **联调验证**。运行 [HikariCP + H2 订单查询](../../labs/hikaricp-pool/README.md)，观察连接都借出时的获取超时，并核对归还连接后订单查询恢复。另见[箱子发布时 REQUIRES_NEW 的连接池耗尽](../../labs/spring-mysql-box-gift-transaction/README.md#pool-acquisition)，用 Spring、HikariCP 及 MySQL 对照取连接超时、同事务及预留连接。

### 将连接池状态导出为 Prometheus 指标

需要观察真实借用状态时，可在启动 HikariCP 前配置 Micrometer 指标工厂并指定池名。运行 [HikariCP + Micrometer Prometheus](../../labs/hikaricp-prometheus-pool-metrics/README.md)，先用 MXBean 确认 JDBC 借用者等待，再抓取指标文本，核对连接归还后空闲额度恢复。[HikariCP 指标](https://github.com/brettwooldridge/HikariCP/wiki/Metrics)

### 归还连接时核对未提交事务

应用在 HikariCP 借出的 JDBC 连接上关闭自动提交并写入记录时，正常流程应在归还前显式提交或回滚。运行 [HikariCP 归还连接实验](../../labs/hikaricp-transaction-cleanup/README.md)，使用单连接池核对归还未提交写入后同会话里的数据状态、自动提交默认值及显式提交的可见性。[HikariCP ProxyConnection](https://github.com/brettwooldridge/HikariCP/blob/HikariCP-7.1.0/src/main/java/com/zaxxer/hikari/pool/ProxyConnection.java)

### 在归还前精确释放 MySQL 命名锁

[发货报表互斥与池化连接](../../labs/mysql-hikari-report-named-lock/README.md)用真实两个会话对照回滚、提交、同会话重入与配对释放。

### 软驱逐不打断借出连接

库存连接需要退役时，软驱逐保留已借用者直到归还，不会提前释放活跃事务。运行 [HikariCP 软驱逐库存连接](../../labs/hikaricp-soft-evict-stock/README.md)，核对事务提交和新物理连接。

### MySQL 报表时区与旧导出隔离

事务回滚不还原 SQL 修改的会话时区。用[报表连接池时区实测](../../labs/hikaricp-mysql-report-time-zone/README.md)核对同一会话归还后的时间窗口，再用固定 UTC 报表池及独立旧导出池隔离。

## Druid

Druid 在 Java 应用内管理 JDBC 连接。安装 `StatFilter` 后，可以按 SQL 模板查看执行次数、错误和耗时。运行 [Druid + MySQL 发货查询](../../labs/druid-mysql-stat/README.md)，核对同一模板下的两个查询结果、达到慢查询阈值的回调，以及连接归还后的连接池状态。[StatFilter](https://github.com/alibaba/druid/blob/1.2.28/core/src/main/java/com/alibaba/druid/filter/stat/StatFilter.java)

## PgBouncer

PgBouncer 位于应用和 PostgreSQL 之间。多个发货服务副本连接它时，事务池让同一数据库和角色的客户端共享后端连接。应用持有事务时会占用一条后端连接，提交或回滚后，PgBouncer 可把它借给排队的另一个客户端。[池模式和配额](https://www.pgbouncer.org/config.html#pool_mode)

把 HikariCP 的 JDBC URL 指向 PgBouncer，保留应用的事务边界。使用 `LISTEN` 的长连接工人可直连 PostgreSQL 或使用会话池。运行 [PgBouncer + PostgreSQL 发货事务](../../labs/pgbouncer-transaction-pool/README.md)，用 `SHOW POOLS` 核对排队，再看提交后后端 PID 和发货状态。[兼容性](https://www.pgbouncer.org/features.html#sql-feature-map-for-pooling-modes)

## ProxySQL

ProxySQL 让多个 MySQL 客户端复用后端连接。把数据库地址加入主机组，设置该后端的连接上限。业务账号通过 ProxySQL 的应用端口访问 MySQL，管理员通过独立端口查询连接池统计。[后端配置](https://proxysql.com/documentation/backend-server-configuration/)

Java 应用保留 HikariCP 和 MyBatis 的事务调用，将 JDBC 地址指向 ProxySQL。活动事务仍占用同一条后端连接，提交后，符合复用条件的连接可以服务别的客户端。运行 [ProxySQL + MySQL 发货事务](../../labs/proxysql-mysql-multiplexing/README.md)，核对连接 ID 和发货状态。[复用条件](https://proxysql.com/documentation/multiplexing/)

## MyBatis

MyBatis 将 Java 接口方法映射到 SQL。通过 XML 或注解配置语句，用 JDBC 参数绑定传入值并映射结果。接入时配置数据源、创建 `SqlSessionFactory` 并注册 Mapper。写入操作可检查受影响行数，用于识别执行结果是否满足业务条件。[Java API](https://mybatis.org/mybatis-3/java-api.html)

运行 [MyBatis + H2 库存条件扣减](../../labs/mybatis-stock-update/README.md)，核对两次并发更新的影响行数和最终库存。

[发货导出绑定与权限范围](../../labs/mysql-shipment-header-page/README.md#mybatis-export-binding)用真实 MySQL 和 Connector/J 验证 SQL 注释内的占位符错误，以及成功但无授权行不能放宽范围。导出还可以同时按[精确渠道和勾选范围](../scenarios/shipment-export-filter.md#exact-channel-selected-export)取交集，勾选为空时不会变成全部导出。

写发货头后用 JDBC 生成键回填，再在同一事务用对应的头 ID 写明细。运行 [MyBatis + H2 发货生成主键](../../labs/mybatis-shipment-generated-keys/README.md)，对照普通、批量 flush 和回滚后对象仍带 ID。

[零现金和订单完成分别筛选](../../labs/mybatis-mysql-order-settlement-filter/README.md)：MyBatis XML 的可选条件显式连接，实际 MySQL 核对会员范围、NULL、零额完成和冲正。

## MyBatis-Plus

MyBatis-Plus 在 MyBatis 上提供 `BaseMapper<T>`、条件构造器与插件。Spring Boot 4 项目通过 `mybatis-plus-spring-boot4-starter` 接入数据源和 Mapper。实体映射到表后，Mapper 自带常见的新增、按主键查询、更新和删除。[Maven 接入](https://baomidou.com/getting-started/install/) · [持久层接口](https://baomidou.com/guides/data-interface/)

活动列表要区分无筛选与候选已查空；条件式 IN 的 false 会省略条件。运行 [MyBatis-Plus＋MySQL 活动候选](../../labs/mybatis-plus-activity-candidates/README.md)，对照真实列表、空结果和时间端点。

若要[分多次请求查看同一版合成活动](../scenarios/activity-candidate-filter.md#activity-snapshot)，首屏用 MyBatis-Plus 选出有序 ID，MySQL 保存有期限的版本。见[跨请求翻页、刷新和过期清理](../../labs/mybatis-plus-activity-candidates/README.md#activity-snapshot)。

若合成活动分页总数和列表不符，先检查[分页插件和读取事务](../scenarios/activity-candidate-filter.md#consistent-page)。[计数后下架的双连接对照](../../labs/mybatis-plus-activity-candidates/README.md#consistent-page)验证同一响应的读取时点，分页结果不能直接作为参与资格。

两个运营同时编辑一个商品时，用 `@Version` 和乐观锁插件让 `updateById` 带上读取时的版本。先保存的人更新数据和版本，旧版本提交的影响行数为 0，调用方可以据此提示刷新并确认修改。[MyBatis-Plus + Spring Boot 4 实测](../../labs/mybatis-plus-optimistic-lock/README.md) · [乐观锁插件](https://baomidou.com/plugins/optimistic-locker/)

多个商家共用一张订单表时，使用 `TenantLineInnerInterceptor` 从服务端确认的租户上下文取 ID。查询、更新和删除带上 `tenant_id` 条件，新增订单由插件填入租户列。Spring Boot 4 搭配 `mybatis-plus-jsqlparser` 运行拦截器。[多租户插件](https://baomidou.com/plugins/tenant/) · [租户隔离实测](../../labs/mybatis-plus-tenant-id/README.md#租户隔离)

订单需要由应用生成主键时，用 `@TableId(type = IdType.ASSIGN_ID)` 配合 Java `Long` 和数据库 `BIGINT`。新增时保持 ID 为空，MyBatis-Plus 自带的雪花生成器分配 ID 并回填实体。[主键注解](https://baomidou.com/reference/annotation/#tableid) · [雪花 ID 实测](../../labs/mybatis-plus-tenant-id/README.md#雪花-id)

库存批量导入可用 `MybatisBatch` 和应用事务包住多个批次。运行 [MyBatis-Plus 库存导入](../../labs/mybatis-plus-batch-stock-import/README.md)，对比分批 flush 后事务内外的可见性，以及后续重复 SKU 触发的整批回滚。[MyBatis-Plus 批量操作](https://baomidou.com/guides/batch-operation/)

### 联表查询按员工仓库权限过滤

同一个发货 Mapper 可通过 MyBatis-Plus `DataPermissionInterceptor` 根据服务端权限附加条件。联合查询用目标表的别名限定仓库列，权限为空时使查询返回空结果。运行 [MyBatis-Plus 仓库权限 + H2](../../labs/mybatis-plus-warehouse-row-permission/README.md)，对照东仓、西仓、跨仓管理员与无权员工的实际 SQL，以及异常调用后的上下文。[MyBatis-Plus 数据权限](https://baomidou.com/plugins/data-permission/)

## jOOQ

jOOQ 用 Java DSL 构建 SQL，由 JDBC 执行。订单按创建时间和主键排序时，可以保存上一页最后一行的排序值，并用 `seek()` 查询后面的记录。排序时间相同时，主键给游标提供唯一的边界。[jOOQ 入门](https://www.jooq.org/doc/3.21/manual/getting-started/tutorials/jooq-in-7-steps/) · [SEEK 子句](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/select-statement/seek-clause/)

运行 [jOOQ + H2 订单分页](../../labs/jooq-seek-pagination/README.md)，在取得第一页后插入一笔新订单，核对偏移分页、游标分页和时间相同的两笔记录。

### 用 MULTISET 查询发货单和货品明细

发货列表需要每张单一行，并在行内返回货品列表时，可用 jOOQ `multiset(select(...))` 加入按发货单关联的有序子查询。运行 [jOOQ MULTISET + H2](../../labs/jooq-shipment-multiset/README.md)，核对数据库实际执行一次、重复明细保留和无明细时的空列表。[jOOQ MULTISET](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/multiset-value-constructor/)

**分组导入与事务边界**：运行 [jOOQ + H2 嵌套事务](../../labs/jooq-h2-shipment-nested-transaction/README.md)，用局部事务 DSL 和保存点跳过指定冲突组，并核对抛出错误时外层整批回滚。

## Hibernate Envers

库存实体使用 Hibernate ORM 管理时，可以通过 Envers 的 `@Audited` 记录随事务提交的实体修订，并用 `AuditReader` 查询历史快照。运行 [Envers 库存历史](../../labs/envers-stock-history/README.md)，在 H2 中核对两笔提交、已刷到库但随后回滚的值，以及最终的库存和修订列表。 [AuditReader](https://docs.hibernate.org/orm/7.4/javadocs/org/hibernate/envers/AuditReader.html)

## Hibernate ORM

Java 服务把发货单和货品明细映射为实体及一对多关联，列表明确需要展开明细时，可在该查询使用 HQL `LEFT JOIN FETCH`。运行 [Hibernate ORM + H2 发货读取](../../labs/hibernate-shipment-fetch-plan/README.md)，用 Hibernate Statistics 对照逐个加载关联的四次 SQL 与一次联结查询，并核对没有明细的发货单仍返回空集合。[Hibernate HQL 关联抓取](https://docs.hibernate.org/orm/7.4/querylanguage/html_single/Hibernate_Query_Language.html#explicit-join-fetch)

## Jdbi

Java 订单服务使用 SQL Object 定义 DAO，把多个 DAO 用 `handle.attach(...)` 绑定在同一次 `inTransaction(...)` 回调中。运行 [Jdbi + H2 订单与审计实验](../../labs/jdbi-order-transaction/README.md)，让第二次写入撞上审计请求号约束，再用独立 JDBC 对照订单回滚和两次 `onDemand()` 调用下的提交结果。[Jdbi 托管事务](https://jdbi.org/releases/3.55.0/#_managed_transactions)

## Apache ShardingSphere-JDBC

ShardingSphere-JDBC 把逻辑表 SQL 路由到数据节点，并合并返回结果。订单按 `order_id` 分表时，在数据源配置里写明各个物理表与分片规则。运行 [ShardingSphere-JDBC + MySQL](../../labs/shardingsphere-mysql-orders/README.md)，观察按订单号定点查表和按状态跨表查询，并核对 MySQL 实际执行的语句。[分片路由](https://shardingsphere.apache.org/document/5.5.3/en/reference/sharding/route/)

## Spring R2DBC

需要从 Reactor 链访问关系库时，可用 `DatabaseClient` 绑定并执行 SQL，使用同一 `ConnectionFactory` 创建 `R2dbcTransactionManager`。运行 [Spring R2DBC + H2 库存事务](../../labs/spring-r2dbc-stock-transaction/README.md)，核对库存条件扣减、订单保存，以及在事务内外处理业务异常有什么区别。[Spring R2DBC 数据访问](https://docs.spring.io/spring-framework/reference/data-access/r2dbc.html)

## PostgreSQL 默认作用域唯一

[承运商全局配额](../../labs/postgres-carrier-default-quota/README.md)对照可空作用域的普通 UNIQUE、NULLS NOT DISTINCT 和 UPSERT 真正读回的结果。

## H2

[仓库盘点原清单续页](../scenarios/warehouse-name-pagination.md#retained-directory)由 ICU4J 排序，H2 文件库存原名和位置。另验[服务重开、撤权争锁和到期回收](../../labs/icu4j-warehouse-cursor-revision/README.md#retained-directory)。

[面单下载与待打印入队](../scenarios/shipment-label-download.md#queue)用 H2 文件库锁定当前签发，核对[旧版迟到、并发重复、换版回滚和新 JVM 重开](../../labs/jdk-http-label-body-budget/README.md#queue)。 两个工位同时领取时，查[领取和换版冲突](../scenarios/shipment-label-download.md#claim)及[行锁等待和强停验收](../../labs/jdk-http-label-body-budget/README.md#claim)。

[商城批量查价](../scenarios/catalog-sku-price-publication.md#bulk-price-version)用 H2 会话表确认补查正在等待发布事务，核对[提交和回滚后的整页价格](../../labs/caffeine-bulk-product-prices/README.md#bulk-price-version)。

[跨仓扫码时间](../../labs/h2-warehouse-scan-offset/README.md)与[发货扫码截止续页](../scenarios/shipment-header-pagination.md#scan-cutoff)实测 OffsetDateTime 的绑定、独立会话读取和 UTC 范围查询。

[门店提货提醒](../scenarios/pickup-reminder.md)写入中断时先区分[提交前后](../scenarios/pickup-reminder.md#before-commit)，[保留死信时可按当前版本补扫](../scenarios/pickup-reminder.md#dead-restart)。用 H2 锁定预约、按版本写站内信，读取时隐藏旧信。见[文件库重开补扫、跳过忙行和 Artemis 消费重投](../../labs/artemis-scheduled-shipment-delivery/README.md#pickup-inbox)。 [接收未确认时进程退出](../scenarios/pickup-reminder.md#pickup-restart)后，用原文件中的站内信判重。一次只查一条却挡住其他预约改期时，对照[有序加锁和按主键加锁](../scenarios/pickup-reminder.md#pickup-backlog)。

测试连接先初始化再重连时，运行 [H2 夹具生命周期](../../labs/h2-shipment-fixture-lifetime/README.md)核对命名内存库、最后连接关闭及显式清理。

H2 是 Java SQL 数据库，可用 JDBC 以嵌入式方式运行。需要在重新打开连接后保留数据时，用 `jdbc:h2:file:...` 指向本地文件。业务表与框架元数据表可以放在同一个数据库，由同一个事务提交。[H2 数据库 URL](https://h2database.com/html/features.html#database_url)

在 [Spring Batch 发货导入](scheduling.md#搭配-h2-续跑发货对账导入)中，H2 保存 CSV 的导入结果和步骤检查点。实验重新打开文件库后读取已提交行，再按持久化进度续跑。[运行方法](../../labs/spring-batch-chunk-restart/README.md)

[订单行未决标识缺失](../scenarios/partial-refund-budget.md#missing-pointer)时还要检查原申请。单行正额原单可[凭独立审批恢复关联](../scenarios/partial-refund-budget.md#restore-pointer)。**订单行退款未决闸门** 见[部分退款场景](../scenarios/partial-refund-budget.md#h2-transaction)。用 JDBC 短事务保留原退款金额。等待付款锁失败查[超时后重算余额](../scenarios/partial-refund-budget.md#busy)。若仓储回执被重复记件，查[验收单号首尾空白](../scenarios/partial-refund-budget.md#receipt-padding)。若分摊为零，改查[退件验收与末件尾差](../scenarios/partial-refund-budget.md#zero-cash-return)，按可信终态记件数，另见[并发验收与重开核账](../../labs/h2-refund-pending-line/README.md#zero-cash-return)。[H2 退款状态与尾差](../../labs/h2-refund-pending-line/README.md#transaction-recovery)用独立连接核对冻结与结算失败回滚、原号重试及调用方事务隔离。`--restart` 另验 JVM 正常退出后重开文件库仍保留未决槽与原金额。[`--crash` 强停核账](../scenarios/partial-refund-budget.md#h2-crash)对比默认写入延迟和 `WRITE_DELAY=0`，用[提交前后两表状态](../../labs/h2-refund-pending-line/README.md#crash-recovery)判断何时只补本地账。若 JDBC 提交报 90067，见[部分退款提交断线](../scenarios/partial-refund-budget.md#h2-commit-cut)和[两种断连的实测对照](../../labs/h2-refund-pending-line/README.md#commit-cut)。这些单行用例的渠道结果为合成输入。 [迁移后先核对拆单身份](../scenarios/partial-refund-budget.md#split-identity)。另对[分笔退款停写状态](../scenarios/partial-refund-budget.md#split-cutover)。 若件数和累计分不符，先[拦截错账再核对](../scenarios/partial-refund-budget.md#h2-refund-basis)。

一张售后单必须整单受理时，用[同一付款的多行正额申请](../scenarios/partial-refund-budget.md#h2-batch)，在付款锁前按固定顺序取得全部行锁。见[第二行失败回滚与逆序重试](../../labs/h2-refund-pending-line/README.md#batch-refund)。

整单先受理、渠道分行给结果时，见[一张售后单部分成功](../scenarios/partial-refund-budget.md#h2-split)。用子号核实同额明细，未知行继续占原付款额度。见[重复确认与旧回执对照](../../labs/h2-refund-pending-line/README.md#split-refund)。

分笔入账时进程退出，只剩付款号和批号，见[强停后找回待查子号](../scenarios/partial-refund-budget.md#h2-split-crash)。[两次重开核账](../../labs/h2-refund-pending-line/README.md#split-crash)分别验证何时要补一笔、何时无需再补。

[H2 多行退款与零分验收](../scenarios/partial-refund-budget.md#h2-shared-payment)在商品行之外锁原付款，按明细重算可用额。见[付款锁等待、超时后重试和文件重开](../../labs/h2-refund-pending-line/README.md#shared-payment)。

## SQLite

[盘点扫码重传与分仓盈亏](../scenarios/warehouse-stocktake-reconciliation.md)按流水判断重放，按仓和 SKU 列差额。[封账与补传](../scenarios/warehouse-stocktake-reconciliation.md#seal)共用写事务规则。

[多券建单](../scenarios/coupon-scoped-threshold.md#coupon-atomic)在单文件中用条件更新核销每张券，失败时连同订单回滚。

[发货快照切版](../scenarios/shipment-export-filter.md#sqlite-published-read-version)：只替换发布指针，独立只读连接固定本次快照版本。 [打开前预约旧版](../scenarios/shipment-export-filter.md#sqlite-retirement-before-open) 防止在途读被回收漏算。

[公开商品双入口选版](../scenarios/box-list-price-view.md#public-cache-entries)用同机 SQLite 保存当前版本，在预检完成后按旧版条件更新。[联调](../../labs/nginx-product-cache-lock/README.md#shared-selection)核对重复发布、迟到更新和锁住版本库时的公开响应。

[发货大报表条件发布](../scenarios/shipment-export-filter.md#private-export)用授权代号和当前尝试约束同一条更新。下载在对象核对前后分两次查询。见[任务表](../../labs/seaweedfs-s3-multipart/delivery.sql)与[并发实测](../../labs/seaweedfs-s3-multipart/delivery_test.go)。

[本地运单复查先定批再写优先级](../scenarios/carrier-create-unknown.md#sealed-local-review-batch)：避免同连接未读完就改索引，重连按原批次回读。

[SQLite 运费费率匹配核对](../../labs/sqlite-freight-rate-cardinality/README.md)：一票两价或缺价时不换版，保留真实 0 分与旧报表，验证事务失败不会发布半批。 先看[独立封账清单](../scenarios/shipment-reconciliation-freshness.md#freight-manifest)，核对免费票遗漏、同额错档、账户同号和提交遇锁后的恢复。 跨批另查[按批准修订发布](../scenarios/shipment-reconciliation-freshness.md#freight-release-fence)，防止同额错费率和迟到旧批覆盖。 版号未变或写版号后金额被改，查[提交前复核与恢复](../scenarios/shipment-reconciliation-freshness.md#freight-final-check)。

[发货文件日期](../scenarios/shipment-file-import.md#sqlite-calendar-date)按原始日历日验格式与日期往返，拒绝跨月归一和 CHECK 表达式为 NULL 的坏数据。[实测与回滚](../../labs/sqlite-shipment-calendar-date/README.md)。

[打包台计划换班](../scenarios/warehouse-quota-reload.md#station-handover)在包裹写事务内核对班次，暂停期间双方均不能登记。[etcd 与 SQLite 联调](../../labs/etcd-packing-station-lease/README.md#station-handover)核对已提交包裹保留和旧任务拒写。

[发货整批登记定向判重](../../labs/sqlite-shipment-targeted-replay/README.md)：只针对原请求键忽略冲突并核对内容，坏件数或第二唯一键错误整批退回。

[提前停领与旧页面重试](../scenarios/coupon-claim-quota.md#campaign-cache)在同一文件中串行处理活动变更和领取，保留原请求回执。Memcached 只缓存版本对应的展示文案。 多会员共享发券额度时，见[MySQL 同库停领重开和总量](../scenarios/coupon-claim-quota.md#lifecycle-global-quota)。

[积分消费者离线后的核账](../scenarios/paid-order-reward.md#reward-audit)先按 JetStream 原发布范围读取，再用 SQLite 只读快照检查事件、订单、核查与隔离记录。另一个连接入账后，需要开启新快照复核。若消息已过期，按[独立 SQLite 回执](../scenarios/paid-order-reward.md#reward-archive)核对封存文件，再读当前账本。 账本匹配只能说明已入账，查本批发布还要核对[各条消息的批号](../scenarios/paid-order-reward.md#reward-batch)。

[离线发货导出同毫秒更正](../../labs/sqlite-shipment-export-revision/README.md)：用业务时间和来源修订选状态，再筛 READY，避免作废运单复活。

[承运账号与运单复合引用](../../labs/sqlite-carrier-composite-reference/README.md)：外键不会拒绝半空键；由业务状态 CHECK 明确两列必须同时存在。

[发货批量回执](../scenarios/shipment-file-import.md#batch-returning-receipts)：Python 批量写后按批号和来源行查 ID，等 SQLite 提交再返回。

[发货导入回执与保存点](../../labs/sqlite-shipment-foreign-keys/README.md#nested-release)：内层 RELEASE 不是提交；用独立连接核对回执可见性。

[先受理库存申请，再发唤醒消息](../scenarios/checkout-stock-reservation.md#trim-reconciliation)。申请、余量和回执在同一个 SQLite 库，用[按号补扫](../../labs/valkey-stream-stock-reclaim/intents.py)处理未发送、未领取或流已裁剪的缺口。

[库存预留消息重投](../scenarios/checkout-stock-reservation.md#worker-recovery)用同一写事务保存条件扣减和业务回执，缺货重试读原结果，同号改量留冲突记录。见[进程退出前后核账](../../labs/valkey-stream-stock-reclaim/README.md#worker-recovery)。

[发货表换批重传](../scenarios/shipment-file-import.md#waybill-ownership)可按供应商限制一票只归一批，保留同批多行。见[旧账检查、并发与整批回滚](../../labs/openpyxl-shipment-text-ids/README.md#waybill-ownership)。

[一份发货表传到 50 MB 断线](../scenarios/shipment-file-import.md#byte-resume)时，SQLite 在同一事务保存完整块和下一偏移。收齐后另开事务写回执、明细并清块。见[写入中强停与末行回滚](../../labs/openpyxl-shipment-text-ids/README.md#byte-resume)。

[未齐发货表自动超期](../scenarios/shipment-file-import.md#expire-workbooks)在写锁内复核收件期限，未等到补扫也能拒绝迟交。见[事务回滚、同一截止时间翻页和核账](../../labs/openpyxl-shipment-text-ids/README.md#expire-workbooks)。

原清单一时取不到，已到期的批次可能在时钟回退后恢复收件。见[补扫先提交到期标记](../scenarios/shipment-file-import.md#clock-rollback)与[锁外查单和清理失败恢复](../../labs/openpyxl-shipment-text-ids/README.md#clock-rollback)。

[分次交发货表](../scenarios/shipment-file-import.md#resume-workbooks)在 SQLite 里保留已验进度，齐套后在同一事务清进度、写正式账。见[读锁阻塞提交及回滚恢复](../../labs/openpyxl-shipment-text-ids/README.md#resume-workbooks)。[撤回未齐批次](../scenarios/shipment-file-import.md#cancel-workbooks)在同一事务保留取消记录、清除暂存，另验[与末份竞争及提交前后强停](../../labs/openpyxl-shipment-text-ids/README.md#cancel-workbooks)。

[同批多份发货表](../scenarios/shipment-file-import.md#multi-file-batch)先用 openpyxl 核对每片清单，再用 `BEGIN IMMEDIATE` 串行检查供应商批次回执。见[本地事务登记与冲突验证](../../labs/openpyxl-shipment-text-ids/README.md#multi-file-batch)。若同一次请求带两份同名表，见[HTTP 接收、回滚及回执查询](../scenarios/shipment-file-import.md#multipart-batch)。

[仓区配额与 etcd 同时回档](../scenarios/warehouse-quota-reload.md#snapshot-recovery)时，用独立 SQLite 记录批准和尝试号。[回环联调](../../labs/pyyaml-warehouse-quota/README.md#snapshot-recovery)核对占号后退出、丢失回执以及三份数据一起恢复时的重复登记。

[Redis 从旧快照恢复后的登录撤销](../scenarios/login-session-availability.md#stale-rdb)用同机 SQLite 逐会话核对。[组合实测](../../labs/redis-session-outage/README.md#stale-rdb)包含锁超时、缺文件，以及两份旧备份一起恢复的反例。另验[Redis Sentinel 切换后按当前表核对登录](../scenarios/login-session-availability.md#sentinel-failover)。同机共用一份表，未测多台主机间的撤销同步。

发布查单回执前先在 SQLite 保存原始计划。若发布确认丢失，核对 JetStream 消息后再用写事务修复绑定。见[抢位、回滚和并发补绑](../scenarios/carrier-create-unknown.md#lost-puback)。若原文不完整，见[正常收件与隔离记录互斥](../scenarios/carrier-create-unknown.md#malformed-receipt)。

[承运商下单结果未知](../scenarios/carrier-create-unknown.md)时先保存稳定意图，再按原引用查单。SQLite 例程分别验证[强停后查原单](../../labs/python-carrier-create-unknown/README.md#worker-killed)、[冲突提交前从收件箱恢复](../scenarios/carrier-create-unknown.md#receipt-inbox)和[冲突落库后重启仍待核查](../scenarios/carrier-create-unknown.md#conflict-review)。承运端使用本机 HTTP 夹具。[主单被旧档覆盖或任务退回待创建](../scenarios/carrier-create-unknown.md#intent-recovery)时，先核对意图与收件记录，见[HTTP 和 JetStream 分别联调](../../labs/python-carrier-create-unknown/README.md#intent-recovery)。首次入库前丢失的响应需有上游副本，见[JetStream 重投与 SQLite 收件关联](../scenarios/carrier-create-unknown.md#receipt-redelivery)。[错票隔离](../scenarios/carrier-create-unknown.md#wrong-ticket)核对隔离写入回滚、提交后强停与原文重放。

[关闭通知对账分类](../scenarios/payment-notify-idempotency.md#closed-reconciliation)：同一订单只保留一条待核查分类，区分全退与未付，不触发资金或库存操作。[关闭原因未知但金额已矛盾](../scenarios/payment-notify-idempotency.md#partial-close)时转人工。另见[后来付款或交易改绑](../scenarios/payment-notify-idempotency.md#order-review-change)和[SQLite 触发器、旧库升级与回滚](../../labs/sqlite-closed-payment-reconciliation/README.md#order-review-change)。若整行同步后已付仍显示未付，见[订单覆盖与跨单占号](../scenarios/payment-notify-idempotency.md#order-sync-replace)和[触发器升级及回滚实测](../../labs/sqlite-closed-payment-reconciliation/README.md#order-sync-replace)。

[支付核查库总额不变却少一张订单](../scenarios/payment-notify-idempotency.md#order-manifest-upgrade)时，核对完整原单清单后再升级。见[SQLite 写锁、清查回滚与原件比对](../../labs/sqlite-closed-payment-reconciliation/README.md#order-manifest-upgrade)。

[发货落库后发布事件](../scenarios/shipment-outbox-event.md)比较本地 Outbox、CDC 及事务消息，分别说明被验证的提交和交付边界。

[SQLite 增量 BLOB 缓存提交](../../labs/sqlite-shipment-blob-staging/README.md)用 zeroblob 和 blobopen 分块接收，仅在长度和摘要校验后换版。

### 避免驱动提交半个发货批次

[Python sqlite3 导入事务](../../labs/sqlite-python-shipment-script-transaction/README.md)用真实临时数据库对照旧式连接中 executescript 的预提交、参数化写入的回滚和修正重试。

### 按检查点结果回收 WAL 空间

长报表仍在读旧快照时，普通检查点可能没有完成全部帧。运行 [SQLite WAL 空间回收](../../labs/sqlite-wal-checkpoint-report/README.md)，核对 PASSIVE 三列、忙状态和退出读事务后的 TRUNCATE。

### 区分普通 ANY、严格 ANY 与文本身份

业务 ID 在应用入口先验证文本，再绑定入库；不要把列亲和性当作接收类型校验。[实测：SQLite 文本运单号](../../labs/sqlite-strict-any-shipment-identity/README.md)。 旧库已丢前导零时，见[依据原件恢复文本身份和包裹归属](../scenarios/shipment-file-import.md#legacy-tracking-text-recovery)。

库存看板换库先查[重复余额和异常数量](../scenarios/stock-display-out-of-order.md#stock-row)。库存读缓存可用固定连接的 `data_version` 感知外部提交。运行 [SQLite 库存缓存](../../labs/sqlite-inventory-cache-data-version/README.md)，确认标记取值顺序及本连接写入需要单独刷新。[盘点导出时看板仍读旧数](../scenarios/stock-display-out-of-order.md#sqlite-reader)时，分离导出和轮询连接。 若发布方更换文件，见[库存快照切库](../scenarios/stock-display-out-of-order.md#sqlite-stock-switch)。

SQLite 将关系数据存入本地文件。适合单机工具、门店应用和本机任务。Java 通过 Xerial SQLite JDBC 打开文件，多个连接共享同一数据库。启用 WAL 后，读事务可以保留自己的快照，同时一个写事务仍能提交。[Xerial JDBC](https://github.com/xerial/sqlite-jdbc) · [SQLite WAL](https://www.sqlite.org/wal.html)

运行 [SQLite + JDBC 发货报表快照](../../labs/sqlite-wal-snapshot/README.md)，核对写入前后的两套读结果，以及第二个写事务和旧快照升级写事务时的错误码。导出给仓库时若不允许[主单跨两个页签](../scenarios/shipment-header-pagination.md#xlsx-whole-shipment)，另见[同一快照内计数、换表和读回](../../labs/apache-poi-shipment-export/README.md#xlsx-whole-shipment)。

### 用保存点隔离导入坏行

同一批出库明细允许跳过某类坏行时，可在外层事务中用保存点撤销该行的全部写入。运行 [SQLite SAVEPOINT 批量导入](../../labs/sqlite-shipment-savepoint/README.md)，核对拒绝记录、正常行提交，以及意外错误时整批回滚。

### 更新运单时不要级联清空包裹

同版异值占满待确认额度时，见[冲突原文与复核记录一起提交](../scenarios/shipment-scan-admission.md#callback-conflict)。回调被其他写入或长读挡住时，见[运单锁忙重试](../scenarios/shipment-scan-admission.md#callback-busy)。仅更新已登记运单时用[回调事务](../scenarios/shipment-scan-admission.md#callback)。允许新增时，用 UPSERT 更新允许的字段，而不是 `INSERT OR REPLACE`。[保留包裹与件数](../../labs/sqlite-shipment-upsert-preserve-parcels/README.md)对照相同主键和无孤立行时，既有包裹仍可能被级联删除。

### 在提交时检查运单与包裹的外键

在开启外键的 SQLite 连接里可以延迟校验到提交，但未补主记录时整批应回滚。运行 [SQLite 运单外键验证](../../labs/sqlite-shipment-foreign-keys/README.md)，对照历史孤立行和新写入行为。

### 防止库存触发器迁移静默漏审计

[SQLite 库存触发器列名](../../labs/sqlite-warehouse-trigger-columns/README.md)用独立连接核对错列名仍可提交库存，以及按实际值变化审计、回滚不留痕。

### 核对触发器计算后的发货事件字段

`RETURNING` 返回的字段可能不含 AFTER 触发器随后写入的值。运行 [SQLite RETURNING 复核](../../labs/sqlite-returning-trigger-outbox/README.md)，按返回主键在同一事务重读件数，将正确值写入待发事件。待发记录已清理时查[归档回执](../scenarios/shipment-outbox-event.md#archive)。若登记进程退出后每包件数已变，按[发货登记重试](../scenarios/shipment-outbox-event.md#producer-replay)区分已提交回读和未提交首写。

### 审计商品类目父级与循环

SQLite 递归 CTE 可以在同步商品目录后沿父节点检查面包屑。暂存孤儿与循环，限定父边数，审计不过不替换对外路径。运行 [SQLite 类目路径审计](../../labs/sqlite-category-path-audit/README.md)，核对旧目录保留和修复后的完整路径。[SQLite WITH](https://sqlite.org/lang_with.html) 上级目录换挂时，见[按祖先链推进叶子版本](../scenarios/catalog-category-approval.md#ancestor-release)及[SQLite、MySQL 和 scikit-learn 联调](../../labs/mysql-catalog-category-approval/README.md#ancestor-release)。

整片叶子漏传仍可通过路径检查。商品已经挂好、旧叶子要下线或拆成父级时，见[类目发布与在售商品迁移](../scenarios/catalog-category-approval.md#category-retirement)。[SQLite 本地文件实测](../../labs/sqlite-category-path-audit/README.md#category-retirement)核对全量审批清单、绑定版本、并发写与提交前后退出。 [同名专区移树](../scenarios/catalog-category-approval.md#same-label-move)按祖先编号复核已挂商品。

### 按有效状态限制唯一运单

通过带谓词的唯一索引保留已取消历史，同时只允许一个有效运单。运行 [有效运单唯一实验](../../labs/sqlite-shipment-active-unique/README.md)，核对两个连接竞争、取消重建与冲突目标。

### 用 Online Backup 复制写入中的数据库

已提交的修改可能还在 WAL，单独复制主文件不能当作在线备份。运行 [SQLite Online Backup 发货库恢复验证](../../labs/sqlite-online-shipment-backup/README.md)及[同一快照校验交接清单](../../labs/sqlite-online-shipment-backup/README.md#pinned-handoff)，对照三种副本中实际可查到的运单，并核对待提交写入不可见。

### 为已有商品表添加 FTS5 搜索

在 SQLite 内使用 FTS5 外部内容表按标题索引，用 `rebuild` 补齐历史行，再用原表触发器同步索引。运行 [SQLite FTS5 商品搜索](../../labs/sqlite-fts5-product-index/README.md)，检查独立连接读取、改名回滚、提交后的关键词和完整性核对。[SQLite FTS5 外部内容表](https://sqlite.org/fts5.html#external_content_tables) [搜索和导出保留相同标点](../scenarios/product-title-search.md#literal-export)。

[商品改名后搜旧词仍会命中](../scenarios/product-title-search.md)时，先核对写入方式和外部内容。主表替换写可能跳过删除触发器。[导入与恢复实测](../../labs/sqlite-fts5-product-index/README.md#fts-import-repair)区分预防、存量重建与提交繁忙时的回滚。乱序更新另看[版本仲裁、删除与 WAL 快照](../scenarios/product-title-search.md#source-revision)。单源版本表和商品主表不符时，先[核对旧写入端并升级](../scenarios/product-title-search.md#version-guards)。供应商独立编号时，见[按商品指定供稿方](../scenarios/product-title-search.md#supplier-authority)与[交接、回滚实测](../../labs/sqlite-fts5-product-index/README.md#supplier-authority)。

## PGlite

Node.js 或浏览器中的运单列表可以在 PGlite 中读取本地 PostgreSQL 数据，用 `live.query` 订阅带参数的查询。运行 [PGlite 发货列表订阅](../../labs/pglite-live-shipment-list/README.md)，验证回滚保留旧状态，提交后列表收到匹配仓库的新状态。[PGlite Live Queries](https://pglite.dev/docs/live-queries)

## SQLAlchemy

[配送路由跨进程刷新](../scenarios/carrier-routing-edit.md#pg-notify)用 PostgreSQL 通知加重连补读。[接单仍读旧时限](../scenarios/carrier-routing-edit.md#route-cache)先区分落库失败和缓存晚回填。[嵌套路由 JSON 变更跟踪](../../labs/sqlalchemy-carrier-nested-config/README.md)对照 MutableDict 就地嵌套编辑、显式替换与已提交的读回。多人保存另见[路由版本冲突](../scenarios/carrier-routing-edit.md)，双击提交查[并发回执核对](../scenarios/carrier-routing-edit.md#parallel)，回包不明时查[同事务回执](../scenarios/carrier-routing-edit.md#receipt)。

Python 服务用 ORM 对象保存发货库存时，可以配置 `version_id_col`，提交更新时核对数据库中的版本。运行 [SQLAlchemy 库存版本](../../labs/sqlalchemy-stock-version/README.md)，验证两个会话保留同一旧版本、第一笔更新提交、第二笔因过期被拒和重新读取后再处理库存。[SQLAlchemy 版本计数器](https://docs.sqlalchemy.org/en/21/orm/versioning.html)

## Drizzle ORM

Node.js 发货任务可用 Drizzle 的 TypeScript 表定义编写库存预留和审计，在同一 SQLite 事务中应用库存条件并记录审计 ID。运行 [Drizzle ORM 库存与审计](../../labs/drizzle-sqlite-inventory-audit/README.md)，用独立读连接核对已提交库存，以及审计重复或库存不足时的数据库状态。[Drizzle 事务](https://orm.drizzle.team/docs/transactions)

## Badger

仓库边缘服务可以用 Badger 为每条承运商报价写入独立 TTL，并在同一数据库中保留长期配置。运行 [Badger 报价有效期](../../labs/badger-carrier-quote-ttl/README.md)，核对关闭重开后原报价期限、短报价到期与其他条目的读出结果。 [Badger WithTTL](https://pkg.go.dev/github.com/dgraph-io/badger/v4#Entry.WithTTL)

## bbolt

Go Worker 把本地发货记录放在 bbolt 时，可用租户前缀限定键范围，在同一个只读事务内用 Cursor 分批续读。运行 [bbolt 发货快照扫描](../../labs/bbolt-tenant-shipment-scan/README.md)，核对另一事务提交新记录后，原快照和新事务的读出差异，以及跨租户续读键和已删续读键的处理。[bbolt Cursor](https://github.com/etcd-io/bbolt/tree/v1.5.0#iterating-over-keys)

## RocksDB

按分区顺序消费发货事件的 Java 服务，可在本机 RocksDB 同一 `WriteBatch` 中写入累计件数和已处理位点。重启后按保存的位点接着读取。运行 [RocksDB + Java 位点实验](../../labs/rocksdb-shipment-checkpoint/README.md)，对照批次提交和分步写入后重新打开数据库，再重放同一事件。[RocksDB 原子写入](https://github.com/facebook/rocksdb/wiki/Basic-Operations#atomic-updates)

## LMDB

[仓库价库映射满后恢复导入](../scenarios/catalog-sku-price-publication.md#map-full)涵盖失败版本检查、扩容和幂等重发。

导入进程扩容后，计价进程先[重新映射并核对批准价](../scenarios/catalog-sku-price-publication.md#map-resized)。在仓库终端维护可离线使用的定价副本时，可把新版本价格和生效标记放到一个写事务中。[价格版本切换](../../labs/lmdb-warehouse-price-generation/README.md)实测中止导入、同事务快照和重开后读取。有重传或并发导入时，见[整版查价防回退](../scenarios/catalog-sku-price-publication.md#offline-release)。 [离线价格明细仍在但缺生效标记](../scenarios/catalog-sku-price-publication.md#missing-active)。 恢复完整旧备份后，在[退货计价入口核对批准版](../scenarios/catalog-sku-price-publication.md#restored-quote)。

## Apache TinkerPop TinkerGraph

仓配系统可将仓库、转运站和门店建成顶点，将配送线路建成带启用标记的有向边。用 Gremlin 查询允许方向及限制在两跳内的路径。运行 [TinkerGraph 仓配线路](../../labs/tinkergraph-warehouse-lanes/README.md)，对照直达、中转、停用、反向和超出跳数的结果。[TinkerPop Gremlin](https://tinkerpop.apache.org/docs/3.8.3/reference/#repeat-step)

## Litestream

依靠 SQLite 文件保存业务状态的服务可以用 Litestream 同步快照与后续 WAL 变更。恢复时将副本写入新数据库，再检查业务数据和 `PRAGMA integrity_check`。运行 [Litestream + SQLite 发货恢复](../../labs/litestream-sqlite-restore/README.md)，核对新提交仍留在 WAL 时能否经副本恢复，以及回滚内容是否被排除。[Litestream 恢复](https://litestream.io/reference/restore/)

## MySQL InnoDB

[支付通知号超宽与原键误占](../scenarios/payment-notify-idempotency.md#notification-key-width)：严格会话下 INSERT IGNORE 仍可能写入截断键；[真实 MySQL 对照](../../labs/mysql-notification-key-width/README.md)比较普通写入与入库前字节校验。

[订单即时加列遇到元数据锁](../../labs/mysql-instant-ddl-metadata-lock/README.md)：核对后到查询排队、迁移超时后恢复和旧 SQL 兼容。

[抽赏实收与渠道待归因](../../labs/mysql-first-payment-attribution/README.md)：按付款事实保留已知实收，区分缺维表和明确排除，独立核对首次抽赏日金额。

[恢复发货关联后查历史孤儿](../scenarios/shipment-file-import.md#mysql-restored-shipment-orphans)：重开外键不补验旧行，按承运账户和文本运单逐票核对。

[部分编辑别误撤商品价格](../scenarios/catalog-sku-price-publication.md#sku-price-edit-intent)：先辨别 JSON 缺字段、null 和整数零，再锁定版本写入。

[到期扫描跳锁配合坏单退避](../scenarios/order-unpaid-timeout.md#mysql-parallel-retry)：不把其他事务持锁记成业务失败，正常订单继续关。

[埋点动作号与一次访问的身份](../scenarios/visit-pv-uv.md#occurrence-identity)：用来源与稳定发生号防重，动作号只用于分组；无可信发生号不推断重发。

[首页访问 Unix 秒的业务日边界](../scenarios/visit-pv-uv.md#epoch-home-day)：会话时区不参与日期筛选，零点附近的访客口径保持一致。

[商品调价与已受理重试](../scenarios/checkout-stock-reservation.md#sku-reprice-replay)：Java/JDBC 先查原回执，首次提交锁读报价和库存；调价后按原键回原订单、原价。

[确认商品价](../scenarios/catalog-sku-price-publication.md#checkout-price-read-view)时不把当前版本与快照旧价拼在一起。[双连接实测](../../labs/mysql-sku-price-read-view/README.md)。

[下单重试](../scenarios/checkout-stock-reservation.md#order-receipt-session-id)按会员与请求号找原单，不使用复用连接的旧自增号。[MySQL 实测](../../labs/mysql-order-receipt-session-id/README.md)。

[关单毫秒边界](../../labs/mysql-order-timeout-millisecond/README.md)：避免整数秒差将未到期变成 0，直接比较同精度 UTC 截止。

[首页渠道汇总与未知渠道](../../labs/mysql-visit-channel-rollup/README.md)：GROUPING 区分真空渠道与总计，同一会员跨渠道由汇总重新去重。

[首页滑屏跨午夜](../scenarios/visit-pv-uv.md#mysql-entry-cohort-depth)：用 MySQL 按访问入口归日，分别核对到达次数和登录人数。

[卡价回填](../scenarios/card-price-precision.md#checked-backfill)从 MySQL 读取原始定点值，分别核对 ClickHouse 中的前价、后价和独立变动额。

[发货单明细 JSON](../../labs/mysql-shipment-json-details/README.md)：当页主单先确定，按稳定原始行号用完整窗口聚合，空单回 []，不合并同 SKU。

[退款同毫秒逐行累计](../../labs/mysql-refund-running-window/README.md)：显式 ROWS、稳定序号及先开窗口后分页，避免同值并算或丢页前金额。

[支付双唯一键交叉冲突](../../labs/mysql-payment-dual-unique/README.md)：upsert 选到一条不代表两键一致；1062 后按商家核对完整身份再认定重投。

[多店首页按组合键去重](../../labs/mysql-visit-tenant-member-key/README.md)：COUNT DISTINCT 多列区分店内会员，登录身份缺失另记。

[同 SKU 多条订单行扣库](../../labs/mysql-grouped-checkout-lines/README.md)：多表 UPDATE 对一个匹配目标只更新一次；先合计需扣数量，再条件扣减并保留原行。

[缺失佣金费率拒绝计提](../../labs/mysql-commission-missing-rate/README.md)：SELECT INTO 查无行可保留本连接旧变量；按结果集确认费率存在，明确零和缺失分开。

[首付日报重算的隐式提交边界](../../labs/mysql-first-payment-truncate-boundary/README.md)：TRUNCATE 不能随事务回滚。小范围同事务按日 DELETE、重插和回执，失败后旧报表仍可读。

订单用券后需核查实收时，按[定稿应付与逐行入账](../scenarios/order-price-reconciliation.md#discount-audit)区分原价和商品行净额。见 [MySQL 分摊与 pandas 核价联调](../../labs/mysql-order-discount-allocation/README.md#discount-audit)。同款分价时见[原行价目表和折后入账](../../labs/mysql-order-discount-allocation/README.md#price-book)，按册匹配单价，按行号核对定稿。 如果差异来自预览和下单，先查[数字行号与分币顺序](../scenarios/coupon-scoped-threshold.md#numeric-line-ties)。[多笔收款归行](../scenarios/order-price-reconciliation.md#payment-lines)需保留计划和实际分录，见[更正期间读取同一批次](../../labs/mysql-order-discount-allocation/README.md#payment-snapshot)。

[限品券范围聚合截断](../scenarios/coupon-scoped-threshold.md#scope-concat)会把部分 SPU 截成另一个合法号。先用关系表 EXISTS 判资格，再合计。[真实 MySQL 对照](../../labs/mysql-coupon-scope/README.md#scope-concat)。 [同活动多档报价](../scenarios/coupon-scoped-threshold.md#promotion-tiers)逐券判档并比较实付。 提交另查[多档核销与规则争锁](../scenarios/coupon-scoped-threshold.md#promotion-tier-checkout)。 [已选券等锁过期不给同价券替换](../scenarios/coupon-scoped-threshold.md#promotion-tier-expiry)。

[运费补录严格判重](../scenarios/shipment-file-import.md#strict-freight-replay)对照 IGNORE 警告及错额变零，使用普通 INSERT、复合键、锁定读和整组回滚。[MySQL 8.0 实测](../../labs/mysql-freight-replay-strict/README.md)。

[Connector/J 会话时区与销售日界](../../labs/mysql-jdbc-sales-timezone/README.md)：另开已对齐时区的连接核对 TIMESTAMP，防止同连接回读掩盖串日。

[渠道 LTV 报表留零注册日期](../../labs/mysql-cohort-payment-ltv/README.md#channel-calendar)：以日期和渠道为主键补齐行，分开未归因、未到齐与真实零。

[箱子换版后补审计](../scenarios/box-gift-transaction-boundary.md#recover-audit)用同事务待办保留原奖品。跳过锁时新版可以先完成，空结果仍需后续补扫。

[定向发券与撤回](../scenarios/coupon-claim-quota.md#targeted-audience)在事务中区分已发回执与新发资格，撤回后重新同意见[冻结授权版本](../scenarios/coupon-claim-quota.md#consent-generation)。消息可能乱序时，[先保留缺号和同号冲突](../scenarios/coupon-claim-quota.md#consent-events)，按原请求查券。最后一次退出没送达时，可[独立核对末号并在等锁后检查时效](../scenarios/coupon-claim-quota.md#consent-tail)。

[优惠券限领与总量](../../labs/mysql-coupon-claim-quota/README.md)：单活动锁下同时验证原请求回执、会员额度和发行总量。
[发券时保存有效期](../../labs/mysql-coupon-claim-quota/README.md#grant-validity)：滚动与固定截止、编辑模板后的原券回执及到期边界。[领券等锁跨固定截止](../scenarios/coupon-claim-quota.md#validity-lock-clock)应独立取锁后的时间，拒发不扣额度。

[推荐页改价后又出现旧价](../scenarios/catalog-sku-price-publication.md#price-cache)时，发布和推进列表版本同事务完成，读端在可重复读快照里查版本与最低价。见 [MySQL 与 Caffeine 并发实测](../../labs/mysql-sku-price-publication/README.md#price-cache)。

[批量换 SPU 时保持最低价整批切换](../scenarios/catalog-sku-price-publication.md#atomic-spu-move)，任一 SKU 过期即回滚关联、价格与列表版本。 也可[分块构建整版并原子切换](../scenarios/catalog-sku-price-publication.md#staged-listing-release)。

[SKU 规格子集与完整匹配](../../labs/mysql-sku-spec-resolution/README.md)区分浏览和加购。普通购物车遇到同一 SKU 改码、重复加购或回执失败，查[按版本写入和原号重放](../scenarios/catalog-sku-spec-resolution.md#cart-add)。 [清空后的购物车代次](../scenarios/catalog-sku-spec-resolution.md#cart-generation)独立于商品版本。 [移出热表](../scenarios/catalog-sku-spec-resolution.md#cart-receipt-archive)后仍按原号查历史。 [购物车换到已有规格](../scenarios/catalog-sku-spec-resolution.md#switch-cart-sku)用 Java/MySQL 事务合并数量。

[拆包订单发货时间](../../labs/mysql-shipment-line-allocation/README.md#order-fulfillment-milestones)：从原行和权威交运事实区分首次、发齐、取消余量后结单。

[发货对账班次回执](../../labs/mysql-shipment-shift-coverage/README.md)：以独立计划为左表，真实区分到期缺回执、已报为零和待完成，补跑回原班次。联动告警见[发货对账按班次独立采集](../scenarios/shipment-reconciliation-freshness.md#shift-monitor)，按仓核对开班时间、宽限截止和输入版本。需要[按已到期班次显示差异](../scenarios/shipment-reconciliation-freshness.md#latest-due)时，先选计划再看回执，缺报留空。动态改班见[按开班时间切换版本](../scenarios/shipment-reconciliation-freshness.md#schedule-cutover)和[清单与监控交接](../scenarios/shipment-reconciliation-freshness.md#schedule-handover)。 另见[补报后的截止审计](../scenarios/shipment-reconciliation-freshness.md#deadline-observation)。

[仓库缺报的连续段](../scenarios/shipment-reconciliation-freshness.md#missing-shift-runs)：MySQL 用计划次序区分总欠报、最长一段和当前连漏。

[券包计数、到期与翻页刷新](../scenarios/coupon-wallet-expiry.md#live-pages)按统一 UTC 时间分类。两条记录读成同一张券先核对[BIGINT 到列表键](../scenarios/coupon-wallet-expiry.md#issue-id)。清空后重复查库先检查[券包页面监听与取消](../scenarios/coupon-wallet-expiry.md#client-stop)。[MySQL 实测](../../labs/mysql-coupon-wallet-expiry/README.md#live-pages)覆盖列表和角标一次读出、同量换券及无写入到期。[券包 HTTP 续页](../scenarios/coupon-wallet-expiry.md#http-cursor)还要处理游标丢失与响应乱序，见[回环请求与检查结果](../../labs/mysql-coupon-wallet-expiry/README.md#http-cursor)。换号后旧页面仍刷新时看[券包回调隔离](../scenarios/coupon-wallet-expiry.md#login-switch)。[领券、用券频繁导致反复跳回首页](../scenarios/coupon-wallet-expiry.md#bounded-refresh)时，见[一次自动刷新与手动恢复实测](../../labs/mysql-coupon-wallet-expiry/README.md#bounded-refresh)。

[发货主单全量导出](../scenarios/shipment-header-pagination.md#xlsx-parent-pages)逐页查单，每单重置明细游标。[发货 XLSX 大单明细分块](../../labs/mysql-poi-shipment-detail-export/README.md)：在同一个只读快照内，用账户、父单和唯一明细 ID 的索引续查，再交给 POI，区分明细查询上限与写入窗口。只按运单对账时，见[同一账户百万运单分表实测](../scenarios/shipment-header-pagination.md#waybill-snapshot)，独立扫描源数据后对比文件有序摘要。

[首付日报发布防倒退](../scenarios/first-payment-cohort.md#publish-generation)：一致读捕获报表快照，写入时核对源代次，在一个事务发布并切指针；验证零人数、并发与回滚。

[按成功付款时点选推广人](../../labs/mysql-referral-payment-time/README.md)：使用付款原号锁定，并用历史关系/费率做一次可审计计提决定。见[佣金场景](../scenarios/commission-settlement-replay.md)。

[卡片同评级涨跌](../scenarios/card-grade-return.md)：先配对同评级成交，再按最新价分档。见 [MySQL 查询与实测](../../labs/mysql-card-grade-return/README.md)。补采重叠或同号改价时，按[来源和事件号核对](../scenarios/card-grade-return.md#page-replay)，[同一事务登记回执、成交与进度](../../labs/mysql-card-grade-return/README.md#page-replay)。
[动态分页与全量发布](../scenarios/card-grade-return.md#snapshot-publication)：同一固定快照全部完成才切换公开榜单，不用去重条数推断覆盖。

[下单结算抢最后一件库存](../scenarios/checkout-stock-reservation.md)：库存不足就整单回滚，重复结算复用原单。见 [Java + MySQL 连接实测](../../labs/mysql-checkout-reservation/README.md)及[同表到期释放](../../labs/mysql-checkout-reservation/README.md#下单和到期还库存用同一套表)。 库存已被下一买家预留时，见[迟到付款入待对账](../../labs/mysql-checkout-reservation/README.md#late-payment)；本例的渠道结果为合成数据。

[限时购物车库存与回执](../scenarios/cart-hold-quantity.md#stock-receipt)在 SKU 锁内同事务调整占用并保留成功结果，提交后按当前预留[修复 Redis 展示](../../labs/mysql-redis-cart-hold/README.md)。
[购物车已冻结转订单](../scenarios/cart-hold-quantity.md#order-handoff)：同库内只转原占用，不再扣可售；比较到期归还与订单接管。
[多 SKU 冻结整单移交](../scenarios/cart-hold-quantity.md#multi-order-handoff)：同库固定加锁顺序，第二行失败回滚首行和订单头。
[跨库建单前回查冻结](../scenarios/cart-hold-quantity.md#prepare-receipt)核对库存主库已提交的预留与参数，再由订单库按操作号裁决。不能直读时由[库存服务核对已冻结的购物车预留](../scenarios/cart-hold-quantity.md#inventory-service)。库存侧[按原号查单补扫](../scenarios/cart-hold-quantity.md#service-recovery)，按预留编号翻页避免待决集合缩小时漏退。

[分库交接待决冻结](../scenarios/cart-hold-quantity.md#cross-db-verdict)用两套 MySQL 验证按原操作号查裁决，未知时保留冻结。回环 HTTP 实测[断线与截断](../scenarios/cart-hold-quantity.md#cross-db-http-recovery)及[同一查单结果含两个相反决定](../scenarios/cart-hold-quantity.md#ambiguous-verdict)。

[购物车版本与旧报价](../../labs/mysql-cart-quote-revision/README.md)：下单和改数量锁同一根行，旧报价拒绝，已受理原单仍可重试；[报价等库存锁跨截止](../../labs/mysql-cart-quote-revision/README.md#quote-deadline-locks)在锁后独立检查。

[合成活动首屏丢回包](../scenarios/activity-candidate-filter.md#activity-first-page-receipt)时，MySQL 同事务保存快照与回执。同键排队后需锁住快照再取时。见[并发重试、回滚、超时和跨期对照](../../labs/mysql-activity-snapshot-receipt/README.md#receipt-waits)。

[按 SPU 限购、按 SKU 扣库存](../../labs/mysql-spu-daily-limit/README.md)：同车和并发订单共享每日用量；缺货回滚额度与库存。 [跨天取消返原 SPU 占用](../scenarios/checkout-stock-reservation.md#spu-cancel-original-hold)：当前用量不减，付款和取消只允许一个状态转换。

[每日限购与跨天取消](../../labs/mysql-daily-purchase-limit/README.md)：额度与库存同事务，取消只释放原业务日。

[装箱冲突核定](../scenarios/shipment-outbox-event.md#delta-review)让收件和审核先锁同一发货单，核对候选后在同一事务保存选择、累计量与连续位置。

[发货落库后发事件](../scenarios/shipment-outbox-event.md)：业务与 Outbox 同一事务，独立 Inbox 核对消费后果。见 [MySQL + JetStream 联调](../../labs/nats-mysql-shipment-outbox/README.md)。

[未付款订单到期关单](../scenarios/order-unpaid-timeout.md)：用条件关单和同库事务归还多个 SKU，核对支付竞争与回滚。见 [MySQL 8.0 实测](../../labs/mysql-order-timeout/README.md)及 [8.4 订单已关但库存未还](../scenarios/order-unpaid-timeout.md#mysql-closed-holds)。[Quartz 节点退出后接管](../scenarios/order-unpaid-timeout.md#quartz-peer-recovery)时要分开查调度记录、订单状态和两笔预留，见[同库核账 SQL](../../labs/quartz-mysql-order-timeout/README.md#jdbc-cluster-takeover)。同库同时占会员券时，另见[关单退原券与旧消息重投](../../labs/mysql-timeout-coupon-return/README.md)，按券实例、原订单和占用代次归还。值班工单可另用 [MySQL 保存冲突原文](../scenarios/order-unpaid-timeout.md#ticket-conflict)，核实后确认告警。[没有事件 ID 的坏告警](../scenarios/order-unpaid-timeout.md#unidentified-alert)在流名不复用时可按归档位置保留二进制原文，见[断线重投实测](../../labs/nats-mysql-order-timeout/README.md#unidentified-alert)。

[关单告警归档沿用原名](../scenarios/order-unpaid-timeout.md#archive-generation)时，[新表](../../labs/nats-mysql-order-timeout/archive_generation.sql)按已登记的流身份分开保存坏消息。有效工单仍按来源与事件号去重。

[一笔付款多次部分退款](../scenarios/partial-refund-budget.md) · [查单退避与转人工](../../labs/mysql-partial-refund-budget/README.md#dispatch-retry)：按付款锁定已退和预占额度，[MySQL 实测](../../labs/mysql-partial-refund-budget/README.md)覆盖两个申请超一分、结果未知与拒绝后释放。 [发送进程强停](../scenarios/partial-refund-budget.md#dispatch-crash)对照发前退出与网关收下未回包，沿原号查，不从本地占额推断是否已发送。 只有全款和全件都确认才返券的约定，见[原券回退条件](../scenarios/partial-refund-budget.md#paid-coupon-return)。

[积分兑换撤销返还对账](../scenarios/wallet-redemption-reversal.md)：按原扣账识别错额和多笔，[MySQL 只读例程](../../labs/mysql-wallet-reversal-audit/README.md)及[同库全额返还一次](../../labs/mysql-wallet-reversal-write/README.md)。[多个原扣账同钱包累加](../scenarios/wallet-redemption-reversal.md#shared-balance)对照流水都已提交但余额被旧值覆盖；[返还与新兑换争余额](../scenarios/wallet-redemption-reversal.md#spend-vs-reversal)以钱包行锁为准；[交互式兑换终态回执](../scenarios/wallet-redemption-reversal.md#terminal-spend-receipt)避免旧拒绝后来扣分。 [同笔扣账部分返还](../scenarios/wallet-redemption-reversal.md#approved-partial)在原行争锁，防止不同子单合计超额。

[钱包和背包价值筛选](../scenarios/wallet-bag-segment.md)：[MySQL 实测](../../labs/mysql-wallet-bag-segment/README.md)区分读到不同时间与真正分开提交；后者另见[两边齐了才发布](../../labs/mysql-wallet-bag-segment/README.md#paired-publication)的 MySQL 并发和回滚实测，已发布证据冲突另见[名单资格暂待核查](../scenarios/wallet-bag-segment.md#historical-conflict)与[原账核准后恢复名单](../scenarios/wallet-bag-segment.md#confirmed-original-review)。

[前后 N 次活动候选](../scenarios/draw-window-candidates.md)：按权威顺序截取记录，再按成员去重，不把参与次数当资格权重。出现撤销时先确认[是否需要递补](../scenarios/draw-window-candidates.md#cancelled-window)，按[两种截取顺序与并发封版证据](../../labs/mysql-draw-window-candidates/README.md#cancelled-window)核对。 如果活动大编号经过浮点转换或参与人对应错误，先[核对每笔原始身份](../scenarios/draw-window-candidates.md#verified-window)。[MySQL 8.4 接入与锁等待实测](../../labs/mysql-draw-window-candidates/README.md#verified-window)。

[邀请贡献榜翻页](../scenarios/invite-contribution-ranking.md)：按版本固定排名和已付筛选，避免翻页中有人上涨而漏掉；[按本月实付筛选](../scenarios/invite-contribution-ranking.md#monthly-spend-filter)不误把零佣金当未消费；[固定消费页码](../scenarios/invite-contribution-ranking.md#pinned-monthly-spend)用于跨页保持口径；[旧版回收后提示刷新](../scenarios/invite-contribution-ranking.md#snapshot-retirement)不跨版本续页；[现行指针与退役留存](../scenarios/invite-contribution-ranking.md#active-snapshot-retention)防止定时清理误删在用榜。[月消费榜发布竞争](../scenarios/invite-contribution-ranking.md#concurrent-spend-publication)用独立事务核对期望版，防止旧读视图覆盖新付款。提交时断线可[按任务号确认邀请榜发布结果](../scenarios/invite-contribution-ranking.md#publication-receipt)，见[只读回执与重试实测](../../labs/mysql-invite-ranking/README.md#publication-receipt)。[MySQL 样例](../../labs/mysql-invite-ranking/README.md)。

[限品优惠券门槛](../scenarios/coupon-scoped-threshold.md)：先按券范围匹配购物车行，再累计合资格金额。叠加全单活动时，另用[最终应付比较示例](../../labs/mysql-coupon-scope/README.md#order-promotion)核对券前、券后门槛与不选券。提交阶段见[活动版本与核销事务](../../labs/mysql-coupon-scope/README.md#promotion-checkout)。[运行 MySQL 8.0 示例](../../labs/mysql-coupon-scope/README.md)，核对满百混合商品、同价多行和改价；[同库核销](../../labs/mysql-coupon-scope/README.md#确认下单与核销)另测同券竞争和订单回滚；[券版本与范围更新](../../labs/mysql-coupon-scope/README.md#coupon-policy-version)验证运营先改、先下单两种顺序。两套规则必须一起改版时，见[券与满减共用一个发布版本](../../labs/mysql-coupon-scope/README.md#promotion-bundle)，用一致快照避免分次读跨过发布。前端两列表用[一次分类的结算预览](../../labs/mysql-coupon-scope/README.md#coupon-lists)，不要用两条条件各算一份。若等待用户券行锁时可能跨过截止点，见[锁后再判有效期](../../labs/mysql-coupon-scope/README.md#coupon-expiry-lock)，注意同一 SQL 语句的取时点。 需要保存可供退款引用的原行金额时，见[优惠分摊与尾差](../scenarios/coupon-scoped-threshold.md#discount-line-snapshot)。

[撤已发券与下单争锁](../../labs/mysql-coupon-revocation-race/README.md)：只撤未占用，写原操作回执。

[销售日报的日界与范围](../scenarios/daily-sales-day-boundary.md)：北京日界不能用 UTC 秒数取模；用原始时间范围筛选并核对实际扫描的索引两列。见 [MySQL 实测](../../labs/mysql-daily-sales-range/README.md)。当商城和收银台有重合，先用[支付身份对账](../../labs/mysql-payment-source-reconciliation/README.md)区分独立交易和重复观测，再给日报。回看历史购买还剩几单，见[按原单扣除退款再统计买家](../scenarios/daily-sales-day-boundary.md#net-rolling-buyers)。

[发货导出筛选](../scenarios/shipment-export-filter.md)：用 MySQL 检查排除名单 NULL、未知渠道和空表原因；另验[异步导出撤权后禁止交付](../../labs/mysql-shipment-header-page/README.md#export-grant-epoch)，锁授权代号再发布，下载时单语句重新校验。

[发货单分页与运单明细](../scenarios/shipment-header-pagination.md)：一单多运单时先分页单据，再连明细，总数与费用按单据；奖品价值另按实际件数与历史/当前单价筛选。见 [MySQL 实测](../../labs/mysql-shipment-header-page/README.md)。

[沉默回流付费](../scenarios/dormant-user-return-payment.md)：核对上次访问、观察覆盖与回访后付款，并与注册后迟到首访分开。见 [MySQL 实测](../../labs/mysql-dormant-return/README.md)。补录时两列相加多算或漏人，查[同一快照下的逐人判断](../scenarios/dormant-user-return-payment.md#paired-release)。

[注册队列留存真零与待统计](../scenarios/signup-cohort-retention.md)：按完整观察日统计精确第 N 天回访，汇总分母随留存窗口变化。见 [MySQL 实测](../../labs/mysql-cohort-retention/README.md)。两端独立交文件时另见[离线比对方案](../scenarios/signup-cohort-retention.md#two-source-retention)。小程序上线或网页停采时，按[观察日的有效来源](../scenarios/signup-cohort-retention.md#source-calendar)判断应交端。

[新客首日消费与累计 LTV](../scenarios/signup-payment-ltv.md)：原注册人数作分母、双支付源覆盖；[累计曲线固定同一批人](../scenarios/signup-payment-ltv.md#same-cohort-curve)。见 [MySQL 实测](../../labs/mysql-cohort-payment-ltv/README.md)。 离线表和 SQL 数值不同，查[同一快照核对](../scenarios/signup-payment-ltv.md#same-snapshot)。

[首日实收和按原付款归属的净额](../scenarios/signup-payment-ltv.md#first-day-net)分别展示，退款缺源或冲突不补零。[多日累计净 LTV](../scenarios/signup-payment-ltv.md#cumulative-net)补充中间缺日阻断和按付款归回跨日退款。净额待核查时，按[时间异常与累计超退](../scenarios/signup-payment-ltv.md#refund-time)在同一快照核对原单和退款明细。 若要复核已发数值，用[固定发布版](../scenarios/signup-payment-ltv.md#published-net)，不要用当前表重算旧报。

[前 N 天 LTV 对应 D(N−1)](../../labs/mysql-cohort-payment-ltv/README.md#dashboard-window-labels)：总额、人均和完整性共享自然日截止线。不同业务时区另查[23/25 小时的首日 LTV](../scenarios/signup-payment-ltv.md#zoned-days)，核对 UTC 边界和双流封账。

[默认地址与发货快照](../scenarios/shipment-address-snapshot.md)：同一 MySQL 行锁决定改址或建立承运意图；旧消息不覆盖新版本；[独立补扫](../scenarios/shipment-address-snapshot.md#destination-sweep)可恢复漏提醒的当前版本。 首单改址阻塞时用[跳过忙单、限制本轮范围并回头补查](../scenarios/shipment-address-snapshot.md#bounded-sweep)。

[商城拆包与原订单行分配](../scenarios/shipment-order-line-allocation.md)：MySQL 订单行余量门禁、复合外键和事务回滚，复用仓库发货但不把 SKU 当行键；[取消未交运包裹](../scenarios/shipment-order-line-allocation.md#cancel-unhanded-parcel)按原行退分配且保留明细；[外部回包丢失](../scenarios/shipment-order-line-allocation.md#handoff-original-reference)只查原承运引用并维持占用；[部分签收](../scenarios/shipment-order-line-allocation.md#child-waybill-signoff)按物理包裹的原订单行计数。

[首次付费统计与补录](../scenarios/first-payment-cohort.md)：完整支付历史分全站和品类算首付，补录后按受影响日期重建。见 [MySQL 查询与重建示例](../../labs/mysql-first-payment-backfill/README.md)，[只追加付款的并发影响日期](../../labs/mysql-first-payment-backfill/README.md#incremental-impact)与[撤销无效事实导致首付后移或消失](../scenarios/first-payment-cohort.md#void-first-fact)。

[首页访问量与登录人数](../scenarios/visit-pv-uv.md)：MySQL 按访问事件记次数、按范围去重非空会员 ID；日期维度保留空日。分析端另用 ClickHouse 时见[MySQL 封账与跨库核对](../scenarios/visit-pv-uv.md#mysql-source-seal)。[MySQL 实测](../../labs/mysql-visit-pv-uv/README.md)。

[商品库存展示防乱序](../scenarios/stock-display-out-of-order.md)：在 MySQL 同事务产生带版本的完整快照与待发记录，Redis 检查版本，冷键从主库回填。

库存缓存缺仓时，用新标识发起一次主库完整查询，分清[缺行与真实零库存](../scenarios/stock-display-out-of-order.md#warehouse-repair)。

[仓区配额整版发布](../scenarios/warehouse-quota-reload.md)：用单事务写入完整版本，再原子切换活动指针；请求固定读相同版本。[MySQL 实测](../../labs/mysql-warehouse-quota-revision/README.md)对照跨发版混读和失败回滚；[旧配额回收](../../labs/mysql-warehouse-quota-revision/README.md#retention)另验已登记的跨连接请求和清理争锁；[提交前后拣货进程强停](../../labs/mysql-warehouse-quota-revision/README.md#dispatch-recovery)按同库原尝试终态决定是否释放。

[支付通知与渠道交易去重](../scenarios/payment-notify-idempotency.md)：既校验通知重投，也按同渠道商户的交易号拦截重复履约；另一笔匹配成功交易进入对账。[MySQL 实测](../../labs/mysql-payment-notify-idempotency/README.md)。

[循环任务领奖重试](../scenarios/repeatable-reward-claim.md)：同一次点击保留请求标识和目标轮次，按同一个 InnoDB 事务写奖励、进度和回执。[MySQL 8.0 实测](../../labs/mysql-repeatable-reward-claim/README.md)，另验[已作废原轮的状态门禁](../../labs/mysql-repeatable-reward-claim/README.md#voided-round)；跨服务见[外部积分回包丢失、查原发放号](../../labs/mysql-repeatable-reward-claim/README.md#external-result-unknown)，只验独立事务与回环 HTTP。若[有奖励流水却没加分](../scenarios/repeatable-reward-claim.md#missing-points-account)，见[锁余额、核对增量和原号恢复](../../labs/mysql-repeatable-reward-claim/README.md#missing-points-account)。 另见[外部积分撤回和发送资格争锁](../scenarios/repeatable-reward-claim.md#external-authorization-void)。首发进程退出后，见[积分查不到时的同号并发恢复](../scenarios/repeatable-reward-claim.md#before-send-crash)。

循环任务进度入口：来源＋原事件号＋任务作用域去重；进度与轮次同库提交。见 [进度去重与解锁实测](../../labs/mysql-repeatable-reward-progress/README.md)。

[MySQL / InnoDB 佣金结算](../scenarios/commission-settlement-replay.md)：锁住账户行再判重，保留两条合法流水，并核对异常回滚。另见 [Connector/J 行数与 1205](../../labs/mysql-commission-settlement/README.md#jdbc-replay)和[实发列表游标与首页摘要](../../labs/mysql-commission-settlement/README.md#grant-page)。多次小额退款只对尚未结算部分另验[用累计净实付计算佣金](../../labs/mysql-commission-settlement/README.md#refund-adjustment)，并用[同库事务](../../labs/mysql-commission-settlement/README.md#refund-release-race)核对退款抢先和结转抢先；[结转后退款待核对](../scenarios/commission-settlement-replay.md#late-refund-review)可按原号重查，不动提现余额。 另见[批量结转跳锁后补回](../scenarios/commission-settlement-replay.md#batch-release-queue)。

[晚退款不追缴结案](../scenarios/commission-settlement-replay.md#refund-review-close)保留原凭证，用退款唯一键防漂移，不生成扣款。

InnoDB 支持行级加锁。任务表可以用 `SELECT ... FOR UPDATE SKIP LOCKED` 让多个事务领取各自可见的可用行，在同一事务更新状态。调用方需要用合适的索引限制扫描范围，并处理事务失败后的重试与领取后的业务恢复。[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.4/en/innodb-locking-reads.html)

运行 [MySQL + JDBC 发货任务领取实验](../../labs/mysql-skip-locked/README.md)，核对 A 持锁、B 领取另一行，以及 A 回滚后 C 接手。提交后 Worker 超时，另见 [MySQL 租约与锁后重验](../../labs/mysql-shipment-lease-claim/README.md)及[方案比较](../scenarios/shipment-task-lease-recovery.md)。需要复制数据时另见 [MySQL Replication](data-pipelines.md#mysql-replication)。

有 Redis 唤醒时，按 MySQL 到期任务补扫，不按待确认数补写业务结果；见[裁剪丢正文的联调](../../labs/redis-mysql-shipment-trim-recovery/README.md)和[恢复旧 RDB 后按原任务号核对回执](../scenarios/shipment-task-lease-recovery.md#rdb-rollback)。

门店按日期查发货流水时，对照访问节点的实际行数，判断复合索引是否缩小了扫描范围。运行 [MySQL 发货流水索引实验](../../labs/mysql-shipment-index/README.md)，用同一条查询核对两份执行计划和返回记录。[MySQL EXPLAIN ANALYZE](https://dev.mysql.com/doc/refman/8.4/en/explain.html#explain-analyze)

承运商补写已有运单的运费时，用唯一键定位原记录，并明确写出要更新的列。运行 [MySQL 运单回调补写](../../labs/mysql-callback-upsert/README.md)，比较两种冲突处理下的主键、人工备注和触发器记录，并检查 `ON DELETE CASCADE` 下的原签收单。[唯一键冲突更新](https://dev.mysql.com/doc/refman/8.4/en/insert-on-duplicate.html) 显式清空时另看[含 NULL 值的修订与待发记录](../scenarios/shipment-header-pagination.md#tracking-null-jdbc)。

[同号运单按原签发签收](../../labs/mysql-carrier-label-identity/README.md)：承运商与账号隔离、保留号码原文，归属不明不更改包裹。

- **优惠后按件部分退款**：锁原付款保护全单额度，用结算行实付快照和成功件数计算本次应退，不重算当前优惠。见 [MySQL 实测](../../labs/mysql-partial-refund-budget/README.md#line-allocation)。当本次只退件不退钱，参考[零分验收与末件尾差](../scenarios/partial-refund-budget.md#mysql-zero-return)，在同一付款锁下分开记录件数和现金。

- **交易锁错误**：1205 和 1213 都走完整退出和回滚，再以业务幂等键开启新事务；和提交结果不明分开处理。[Java/MySQL 两 SKU 联调](../../labs/mysql-checkout-reservation/README.md#lock-retry)。若提交断线、结果未知，见[回环 TCP/TLS 断线与同键确认](../../labs/mysql-checkout-reservation/README.md#commit-gap)。

### JSON 范围数组的多值索引

[按 SPU 找券候选](../scenarios/coupon-scoped-threshold.md#json-multivalue-scope)：限定范围的数值查找与全场券分支分开，空数组不会误当全场。

## MySQL JSON_TABLE

物流服务将回调保存到 MySQL JSON 列，SQL 可用 `JSON_TABLE` 拆出费用行，以 `FOR ORDINALITY` 保留原数组中的位置，并把金额转为 `DECIMAL`。运行 [MySQL 发货费用对账](../../labs/mysql-json-table-shipment-fees/README.md)，核对完整单据的合计，以及金额字段缺失、显式 JSON `null` 和类型不符的处理。[MySQL 8.4 JSON_TABLE](https://dev.mysql.com/doc/refman/8.4/en/json-table-functions.html) [费用转两位前先校验](../../labs/mysql-json-table-shipment-fees/README.md#exact-cents)，避免次分金额被直接舍入。 若关心原文重复字段或入库后看不见的精度，先走[原字节门禁与事务回执](../scenarios/shipment-reconciliation-freshness.md#raw-fee-bytes)。

## Apache Cassandra

仓库 SKU 的库存行保存在 Cassandra 的同一分区时，可以用轻量事务 `UPDATE ... IF` 验证数量和版本后写入。运行 [最后一件库存预占](../../labs/cassandra-single-unit-lwt/README.md)，让两个独立客户端同时抢同一件库存，再核对获胜订单及补货后旧版本重试。[Cassandra 条件更新](https://cassandra.apache.org/doc/5.0.9/cassandra/developing/cql/dml.html#update-statement)

## Psycopg 3

Python 服务批量写入发货数据时，可用 Psycopg 的 Pipeline 将多条命令提交给 PostgreSQL，再在明确的同步点获取结果。运行 [Psycopg Pipeline 发货批次](../../labs/psycopg-pipeline-shipment-batches/README.md)，核对一个错误如何回滚该组，以及同一个 Pipeline 同步后能否提交下一组。[Psycopg Pipeline](https://www.psycopg.org/psycopg3/docs/advanced/pipeline.html)

## PostgreSQL

[并发发货登记回执](../scenarios/shipment-outbox-event.md#pg-receipt-statement-snapshot)：READ COMMITTED 下冲突判定和同语句读取可能看到不同状态，回查应另起语句。

[佣金结算重放](../scenarios/commission-settlement-replay.md)：操作主键挡重放，流水方向保留两条合法变动。

[佣金实发固定清单](../../labs/mysql-commission-export-fence/README.md)：同账户原子发布序号；最大自增 ID 反例、锁等待和回滚实测。

[支付回调重复与冲突](../scenarios/payment-notify-idempotency.md)：PostgreSQL 仅按通知去重时，订单锁能保护单张订单。若一笔收款可能换通知号指向另一单，见[按交易号拦截跨单履约](../scenarios/payment-notify-idempotency.md#pg-trade)和[抢占、回滚与重试实测](../../labs/postgres-payment-notify-idempotency/README.md#pg-trade)。另有 [MySQL 交易号按字节判重](../../labs/mysql-payment-notify-idempotency/README.md#opaque-payment-keys)，验证需区分大小写的号不被字符规则合并。

[发货任务超时重领](../scenarios/shipment-task-lease-recovery.md)比较数据库租约代数与 Redis 消息确认，防止迟到回执覆写新结果。

[未付款订单到期关单](../scenarios/order-unpaid-timeout.md)：使用 [PostgreSQL 条件更新与库存归还](../../labs/postgres-order-timeout-close/README.md) 区分扫描候选、竞争获胜者与幂等释放。回调重发要查[交易号与复核记录](../scenarios/order-unpaid-timeout.md#pg-payment-decision)。库存曾提前归还时，见[付款回调复核](../scenarios/order-unpaid-timeout.md#pg-payment-release)。热门库存行导致首批订单反复超时时，见[到期订单分页补扫](../scenarios/order-unpaid-timeout.md#pg-shared-stock)及[第 101 单和并发库存核对](../../labs/postgres-order-timeout-close/README.md#shared-stock-page)。一单多行预留时，见[多 SKU 统一顺序和整单回滚](../scenarios/order-unpaid-timeout.md#pg-multi-sku)。遇其他写入方逆序取锁，见[死锁后重查付款状态与有限重试](../scenarios/order-unpaid-timeout.md#pg-deadlock)。已归还部分库存时查[关单隔离](../scenarios/order-unpaid-timeout.md#pg-prior-release)。历史预留缺行或错货时，见[关单前核对实际占用](../scenarios/order-unpaid-timeout.md#pg-hold-receipt)及[补缺和付款竞争实测](../../labs/postgres-order-timeout-close/README.md#hold-receipt)。

[发货事务整体时限](../../labs/postgres-shipment-transaction-budget/README.md)实测 statement_timeout 与 PostgreSQL 17 transaction_timeout 的不同边界，以及超时后已提交状态。

### 保护至少一座接单月台

[Serializable 月台实验](../../labs/postgres-last-dock-serializable/README.md)对照两个事务更新不同行的偏斜；收到 40001 重新执行整个业务决策。

### 领取任务后拒绝旧代完成回执

[PostgreSQL 发货租约](../../labs/postgres-shipment-lease-claim/README.md)使用多连接对照 SKIP LOCKED、事务回滚与到期重领。发货回执在等锁时过期或报 55P03，查[单库锁后判断及重试](../scenarios/shipment-task-lease-recovery.md#pg-lease-wait)。[与 Redis 联调](../../labs/redis-postgres-shipment-lease/README.md#stream-db-lock)验证 55P03、回执插入失败与重试，事务回滚后保留待确认消息。另见[发货 Worker 强停后查提交结果](../scenarios/shipment-task-lease-recovery.md#worker-exit)与[进程中断实测](../../labs/redis-postgres-shipment-lease/README.md#worker-exit)。若写入端还活着却等不到回包，见[发货提交断流后查库再确认](../scenarios/shipment-task-lease-recovery.md#commit-link)。

若重投的是[发货耗时报告](../scenarios/shipment-latency-slo.md#durable-inbox)，按渠道、分钟和上报进程代次核对原始达标数和压缩分布，见[pgJDBC 与 HdrHistogram 多进程验证](../../labs/hdrhistogram-replica-percentile/README.md#durable-inbox)。

### 按仓库时区计算发货 SLA

自然日与精确小时用不同算法，显式写出仓库时区而不是继承连接设置。[实测：跨夏令时的发货截止](../../labs/postgres-shipment-sla-clock/README.md)。

### 按业务键合并批量库存版本

暂存原始批次，拒绝同版本不同量并检查目标版本，再写每仓每 SKU 的最新快照。[实测：批量冲突、去重和库存快照重放](../../labs/postgres-stock-batch-revision-merge/README.md)。

多个商家共用订单表时，可以用 PostgreSQL 行级安全策略按数据库角色限制可见行和可写内容。运行 [PostgreSQL 行级安全与商家订单](../../labs/postgresql-rls-store-orders/README.md)，核对两个独立登录角色的无过滤查询、无过滤更新和跨商家拒绝。[PostgreSQL 行级安全](https://www.postgresql.org/docs/19/ddl-rowsecurity.html)

[发货批次 NOTIFY 合并](../../labs/postgres-shipment-notify-batch/README.md)：按待发表批次登记回执，另做周期补扫，不能按通知条数计发货。 已有回执导致整批回滚时，见[发货待办同号同量复用和异量核查](../scenarios/shipment-outbox-event.md#postgres-batch-review)及[本库恢复验证](../../labs/postgres-shipment-notify-batch/README.md#postgres-batch-review)。

PostgreSQL 会在写入事务提交后，把 `NOTIFY` 发送给同一数据库中已用 `LISTEN` 注册的会话。Java 工作者可用独立的 pgJDBC 连接等待通知，收到待办 ID 后查业务表。启动和重新连接时先注册监听并提交，再查询待办表，以找回监听空窗期产生的记录。[LISTEN](https://www.postgresql.org/docs/17/sql-listen.html) · [NOTIFY](https://www.postgresql.org/docs/17/sql-notify.html) · [pgJDBC 通知示例](https://jdbc.postgresql.org/documentation/server-prepare/#listen--notify)

运行 [PostgreSQL + JDBC 发货待办实验](../../labs/postgres-listen-notify/README.md)，核对提交后可读、回滚无记录和晚接入补扫。需要让独立下游按位点消费业务事件时，另见 [PostgreSQL 事务 Outbox + Debezium](../../labs/debezium-postgres-outbox/README.md)。

**事务锁与会话锁**：运行 [PostgreSQL 日报 advisory lock](../../labs/postgres-advisory-report-scope/README.md)，核对同仓竞争、提交释放、连接关闭与结果去重。

### 扣库存等锁超时后回滚整笔

使用 `SET LOCAL lock_timeout` 限制锁等待；捕获 SQLSTATE 后先回滚，再在新事务重做有条件的更新和流水。运行 [PostgreSQL 库存行锁超时](../../labs/postgres-stock-lock-timeout/README.md)，核对 55P03、25P02、57014 和库存出账。

### 先约束新件数再验证历史

安装 CHECK NOT VALID 后先验新写入，然后按业务依据修复存量再 VALIDATE。[发货件数约束](../../labs/postgres-shipment-check-not-valid/README.md)核对两个连接的写入、目录状态和件数。

### 复核并发建立的运单唯一索引

历史重复数据会让 PostgreSQL 并发构建唯一索引失败并留下无效对象，同名重试不等于成功。运行 [PostgreSQL 运单索引发布门禁](../../labs/postgres-concurrent-shipment-index/README.md)，核对系统目录及同商家拒绝重复。

### 拒绝同月台的重叠预约

[月台预约与改期](../scenarios/dock-slot-booking.md)比较单车位整点唯一索引与 GiST 区间排他。多辆车共用、位置可互换时，按[共享容量与区间峰值](../scenarios/dock-slot-booking.md#shared-capacity)复核，避免把交接时的两张预约算成同时在场。任意时段只约束有效预约，保留取消记录。见[改约撞期、旧版取消和并发等待实测](../../labs/postgres-dock-slot-exclusion/README.md#dock-evidence)。需要整段固定位置或宽车占相邻两位时，按[核准布局选位](../scenarios/dock-slot-booking.md#fixed-bays)。另见[在线调低一个月台的容量](../scenarios/dock-slot-booking.md#capacity-resize)及[同月台两车原子交换时段](../scenarios/dock-slot-booking.md#atomic-swap)。 接口回包不确定时走[两车交换与原回执](../scenarios/dock-slot-booking.md#swap-receipt)。

候补转正后怕漏提醒，查[同事务写入站内提醒](../scenarios/dock-slot-booking.md#promotion-inbox)。单车位允许自动候补时，用[取消后按登记顺序补位](../scenarios/dock-slot-booking.md#waitlist)。同一月台持锁检查整个时段，区分历史回执与当前版本。见[并发验证及核对查询](../../labs/postgres-dock-slot-exclusion/README.md#waitlist)。

司机选择两个当地时刻时，先[校验两个偏移再写入 PostgreSQL](../scenarios/dock-slot-booking.md#local-booking)，按[申请回执与当前时段查询](../../labs/postgres-dock-slot-exclusion/local_receipt.sql)核对改约前后。

[卸货月台分时检修](../scenarios/dock-slot-booking.md#maintenance-window)用同一行锁核对车辆和检修的加权峰值，防止午间停用名额被跨段预约占走。见[PostgreSQL 接线与核账 SQL](../../labs/postgres-dock-slot-exclusion/README.md#maintenance-window)。

[指定卸货位检修](../scenarios/dock-slot-booking.md#bay-maintenance)时，PostgreSQL 让工单与车共用位置和时间的排他约束。见[宽车避让、检修延长失败和旧取消误放位置](../../labs/postgres-dock-slot-exclusion/README.md#bay-maintenance)。

首次预约可选多个月台时，用[按司机偏好分配](../scenarios/dock-slot-booking.md#preferred-docks)，统一顺序锁定再按意愿选位。见[首选检修与两车竞争](../../labs/postgres-dock-slot-exclusion/README.md#preferred-docks)。

[已约宽车原时段改去另一月台](../scenarios/dock-slot-booking.md#bay-transfer)时，同序锁两台并复查占位。见[目标检修保位、改派回滚和反向等待](../../labs/postgres-dock-slot-exclusion/README.md#bay-transfer)。

[批量复制 SKU 的身份与冲突](../scenarios/catalog-sku-copy-identity.md)：Node 计划用精确大整数；MySQL 同事务写目标行和回执，冲突不覆盖。

[复制前有人改价](../scenarios/catalog-sku-copy-identity.md#reviewed-copy)时，区分按写入时价格复制和按已确认的预览复制。后者由 MySQL 保存整批版本并锁后核对，见[同号重建、双击确认和超时重试](../../labs/mysql-sku-copy/README.md#reviewed-copy)。

- **结算限送**：[按提交时规则复核配送省份](../scenarios/checkout-stock-reservation.md#限送商品预览通过提交时规则或地址已变)：MySQL 同库锁定规则版本与地址，保护新订单，并保留已受理订单的原请求回执。

- **钱包流水分类**：[稳定业务码与历史备注](../scenarios/wallet-event-codes.md)：Java 枚举显式映射、MySQL 按代码和币种汇总；上层文案不回写账本。 担心等额换单时先查[Parquet 留存明细](../scenarios/wallet-event-codes.md#frozen)。离线复算见[DuckDB 分类版本](../scenarios/wallet-event-codes.md#revision)。大编号查错账户或充值期间小计不符时，见[账户范围与一致读](../scenarios/wallet-event-codes.md#statement-snapshot)和[双连接实测](../../labs/mysql-wallet-event-codes/README.md#statement-snapshot)。

- **PostgreSQL 排行榜奖励积分**　[发放进程中断后续发](../scenarios/leaderboard-award-cutoff.md#points-wallet)从 SQLite 读取已发布资格，按人和席位拦截重复，每笔流水与余额一起提交。若全榜第一没有参赛资格，见[按封存名册发分与恢复](../scenarios/leaderboard-award-cutoff.md#filtered-wallet)。 旧库重导后先[核对 SQLite 审批号和原期次](../scenarios/leaderboard-award-cutoff.md#history-guard)。

[MySQL 退款终态与提交回执竞争](../scenarios/partial-refund-budget.md#late-submit-reply)：两种写入顺序下同事务结算，不让迟到超时撤销成功。

[MySQL 订单扩列后的活跃写入与回填](../scenarios/order-schema-online-migration.md#legacy-writer-backfill)：旧实例还在写时，用逐行核对拦住填满却填错。

[Connector/J 文本运单参数](../scenarios/shipment-file-import.md#mysql-tracking-text-binding)：保留前导零与相邻长号，不把 VARCHAR 标识绑成 Long。

[Connector/J 发货文件分批写入](../scenarios/shipment-file-import.md#jdbc-batch-rollback)：驱动批处理报错不等于整份文件回滚；用同一 InnoDB 事务控制可见性。
