# Apache Camel 用 JDBC 去重仓库跨重启跳过发货事件

订单事件来源可能重复投递。发货历史路由若每次都写一行，同一次支付会在历史中出现多次。Camel 的 Idempotent Consumer 用事件 ID 识别重投，JDBC 仓库把已收录的 ID 存到数据库。路由关闭并重新启动后，新的 Camel Context 仍能读取同一份去重记录。

| 组件 | 在项目中的分工 |
| --- | --- |
| Camel Direct 与 Idempotent Consumer | 同步接收发货事件，从 `eventId` 请求头取键，跳过已经收录的 ID。 |
| `camel-sql` 的 `JdbcMessageIdRepository` | 将 `processorName` 和 `messageId` 存入持久化去重仓库。 |
| H2 文件库 | 在临时目录持久保存仓库键和业务历史，两套 Camel Context 访问同一个数据库文件。 |

## 接入步骤

1. 将 `camel-core-engine`、`camel-core-languages`、`camel-direct` 与 `camel-sql` 固定为同一版本。给仓库提供 JDBC `DataSource`，再创建 `new JdbcMessageIdRepository(dataSource, "shipment-history")`。同一路由升级或重启时保持这个处理器名称和数据库不变。[实验 POM](pom.xml) · [Camel JDBC 去重仓库](https://camel.apache.org/components/4.22.x/sql-component.html#_using_the_jdbc_based_idempotent_repository)
2. 使用来源系统的稳定事件 ID。一次重投沿用原始 ID。订单号用于标识订单，同一订单的支付和发货事件可以有不同 ID。
3. 将业务操作放入 Idempotent Consumer 的处理块。默认表 `CAMEL_MESSAGEPROCESSED` 以 `(processorName, messageId)` 为主键。实验由仓库创建这张表。使用迁移管理表结构时，可预建带相同唯一约束的表，再将 `createTableIfNotExists` 设为 `false`。[路由与测试代码](src/test/java/io/github/middlewarelab/cameljdbcdedup/PersistentEventDedupTest.java)

```java
from("direct:shipment-events")
    .idempotentConsumer(header("eventId"), repository)
        .eager(true)
        .skipDuplicate(true)
        .removeOnFailure(true)
        .process(shipmentWriter)
    .end();
```

## 运行与验证

准备 JDK 17+ 和可下载 Maven 依赖的网络。从仓库根目录执行。

```sh
./mvnw -B -ntp -f labs/camel-jdbc-event-dedup/pom.xml clean test
```

测试先写入支付事件，然后关闭 Context 和生产模板。在同一 JVM 中创建新的 Context、JDBC 数据源和仓库对象，重新打开原来的 H2 文件。业务历史表允许相同事件 ID 写入多行，因此直接查表可以核对 Camel 是否阻止了第二次写入。临时数据库随测试清理。

| 阶段 | 实测结果 |
| --- | --- |
| 首次提交 `event-101-paid` | 订单 101 写入一条 `PAID` 历史，仓库保留支付事件 ID。 |
| 新 Context 收到原支付事件 | Exchange 标记为重复，历史仍只有一条。 |
| 新 Context 收到 `event-101-shipped` | 同一订单追加一条 `SHIPPED` 历史。最终业务表为两行，去重仓库有对应的两个事件 ID。 |

2026-12-03 在 macOS ARM64、JDK 17.0.16、Camel 4.22.3 LTS 和 H2 2.5.252 上实测，1 项测试通过。实验使用 `direct:` 端点和本地 H2 文件，无需消息队列或外部数据库。

## 事务边界

本例在处理前写入去重键，业务处理器通过另一条 JDBC 连接提交历史。即便使用同一个数据库文件，这两个操作也有各自的事务边界。`removeOnFailure(true)` 可在 Camel 收到 Exchange 失败完成通知时移除键。进程如果在键写入后、历史提交前崩溃，键可能已经留在仓库里。要求业务变更与去重一起提交时，可在业务数据库事务内按事件 ID 登记处理记录并写入业务数据。本实验验证正常关闭与重启后的重投行为。[Idempotent Consumer 选项](https://camel.apache.org/components/4.22.x/eips/idempotentConsumer-eip.html) · [JDBC 仓库的崩溃边界](https://camel.apache.org/components/4.22.x/sql-component.html#_orphan_lock_aware_jdbc_idempotentrepository)

## 官方资料

- [Apache Camel 4.22.3 LTS](https://camel.apache.org/releases/release-4.22.3/) · [JdbcMessageIdRepository 4.22.3 源码](https://github.com/apache/camel/blob/camel-4.22.3/components/camel-sql/src/main/java/org/apache/camel/processor/idempotent/jdbc/JdbcMessageIdRepository.java)
- [H2 持久化数据库连接 URL](https://h2database.com/html/features.html#database_url)

<a id="transactional-receipt-crash"></a>

## 去重键已写，发货历史还没落库就退出，怎样补回来？

**解决什么问题？** 发货事件 201（12 件）进入 Camel 路由，JDBC 仓库先记下收到的事件号，业务历史尚未写入时进程突然退出。重启后同号重送可能被旧键拦下，历史反而永久少一笔。这和正常处理器抛错后收到 Exchange 失败完成通知不同。

**怎么使用？** 需要保证本库业务入账时，不再在业务事务外先用去重过滤挡住原事件。Camel 负责接收、路由和错误传播；业务 Processor 使用一条 JDBC 连接关闭自动提交，以事件号的唯一约束写入收件记录，再写业务历史，同一次提交才表示已处理。若消息重复，查已提交收件记录中的业务内容，同内容返回原结果，改件数记冲突而不是再次入账。实际接消息队列时，数据库事务成功后才确认消息；本例只验证同步 Direct 路由和本库效果，不使用实际 Broker。

在 [CrashRecoveryTest.java](src/test/java/io/github/middlewarelab/cameljdbcdedup/CrashRecoveryTest.java) 中可看完整 Processor `record`、控制路由和三次独立子 JVM 突然退出。H2 文件库使用本例专属目录以及 `WRITE_DELAY=0`；强停分支仅为测试注入，不复制到业务代码。关系表将原事件号作为唯一收件键。业务历史表允许重记，方便直接核对防重效果。迁移已有独立去重仓库时，先对照实际业务历史查漏；已有去重键本身不能证明业务完成。正式 MySQL 项目将事务逻辑接在 Service 或消费端，参见[同库 Outbox 和 Inbox](../nats-mysql-shipment-outbox/README.md)，勿把这个 H2 的 SQLState 或锁性能直接外推到 MySQL。

常规完整 JDK 与 Maven 网络环境用：
```sh
./mvnw -B -ntp -f labs/camel-jdbc-event-dedup/pom.xml test
```

若 Maven 解析失败而 curl 可以访问 Maven Central，Linux/JDK 21 可用本轮实际验收的独立入口（Bash、curl、sha256sum）：
```sh
bash labs/camel-jdbc-event-dedup/verify-direct.sh
```
[依赖锁](direct-deps.lock)固定官方 Central 发布的版本与下载字节的 SHA-256；直接编译和 JUnit Console 只用本轮临时目录，不更改 Maven 缓存。这里编译 source/target 17，但仅在 JDK 21 上运行验证。

2026-12-22 云端 Debian 13 x86_64、JDK 21.0.13.1、Camel 4.22.3、H2 2.5.252、JUnit Platform 1.12.2：

| 控制点 | 重新打开数据库的实际结果 |
| --- | --- |
| 独立 JDBC 去重仓库写入后、业务 Processor 尚未执行写入时强停 | 1 个去重键、0 条发货历史；再次经过原路由仍被跳过 |
| 收件与发货历史在同一 H2 事务，提交前强停 | 收件 0、发货历史 0，可按原号再处理 |
| 同一事务提交后强停，新的 Camel Context 重送 | 收件 1、历史 1（12 件）；改为 99 件的同号内容返回冲突，历史仍为 12 |

原正常重启测试与新增强停测试一起通过。Maven Wrapper 下载成功，但普通 Maven 测试因 Maven 自身解析 Central 域名失败而未进入编译；用官方 jar 和直接 JUnit 入口实测。未验证 OS 掉电、真实网络断开、消息确认、跨库副作用、业务并发吞吐或 MySQL 迁移。

参考：[Camel Idempotent Consumer](https://camel.apache.org/components/4.22.x/eips/idempotentConsumer-eip.html)、[Camel JDBC 仓库](https://camel.apache.org/components/4.22.x/sql-component.html#_using_the_jdbc_based_idempotent_repository)、[H2 数据库事务设置](https://h2database.com/html/features.html)、[源码](https://github.com/apache/camel/blob/camel-4.22.3/components/camel-sql/src/main/java/org/apache/camel/processor/idempotent/jdbc/JdbcMessageIdRepository.java)。
