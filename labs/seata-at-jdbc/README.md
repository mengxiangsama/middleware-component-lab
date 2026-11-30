# Apache Seata AT + PostgreSQL 订单与库存事务

## 在项目中解决什么问题

订单库先创建订单，库存库随后扣减库存。两个库各自提交后，如果下单流程发现业务错误，应用仍需要撤销前面已经完成的写入。Seata AT 用一个全局事务 ID（XID）关联两个数据库分支，由 Seata Server 决定全局提交或回滚。PostgreSQL 存储业务记录和回滚日志 `undo_log`。

AT 的第一阶段由 JDBC 代理把业务数据和回滚日志写进同一个本地事务。收到全局回滚后，代理使用日志恢复业务数据。全局提交时，回滚日志由 Seata 清理。[Seata AT 两阶段机制](https://seata.apache.org/docs/dev/mode/at-mode/)

## 怎么接入

1. 准备 Seata Server，给应用分配一个事务组并映射到协调器集群。实验使用文件注册、文件配置和一个协调器。[客户端注册配置](src/test/resources/registry.conf) · [事务组配置](src/test/resources/file.conf)
2. Java 应用加入 `org.apache.seata:seata-all:2.6.0`。本例直接使用 SDK，并加入默认回滚日志序列化所需的 `jackson-datatype-jsr310`。在每个参与的 PostgreSQL 库运行 `undo_log` 建表 SQL，用 `DataSourceProxy` 包装对应的业务数据源。[Maven 依赖](pom.xml) · [PostgreSQL 建表入口](src/test/resources/undo_log.sql)
3. 发起方用 Seata API 开始全局事务，订单和库存操作使用代理数据源并共享 XID。全部业务步骤成功后提交，遇到业务失败后回滚。实验在一个 Java 应用里接入两套独立 PostgreSQL 实例。拆成独立服务时，每个参与方都要接入代理数据源，并通过所用 RPC 集成传播 XID。[Java 实验](src/test/java/io/github/middlewarelab/seata/SeataAtTransactionTest.java) · [Seata 接入指南](https://seata.apache.org/docs/ops/deploy-guide-beginner/)

Spring Boot 项目可以用 `seata-spring-boot-starter`，通过 `seata.tx-service-group` 配置事务组，启用 AT 数据源代理，在跨库业务入口使用 `@GlobalTransactional`。业务失败要传回全局事务入口，才能按回滚规则处理。[Spring Boot 集成](https://seata.apache.org/docs/ops/deploy-guide-beginner/)

## 怎么运行

准备 JDK 25 和 Apache Seata 2.6.0 的官方二进制包。把压缩包和官方 `.sha512` 文件放在同一个目录后校验，再解压。[Apache Seata 下载与校验说明](https://seata.apache.org/download/seata-server/)

```sh
shasum -a 512 -c apache-seata-2.6.0-incubating-bin.tar.gz.sha512
tar -xzf apache-seata-2.6.0-incubating-bin.tar.gz
```

在第一个终端启动协调器。把 `SEATA_DIST` 指向解压后包含 `conf`、`lib` 和 `target` 的 `seata-server` 目录，把 `JAVA_HOME` 设为 JDK 25 的目录。服务使用临时工作目录保存文件事务状态和日志。

```sh
export SEATA_DIST=/absolute/path/apache-seata-2.6.0-incubating-bin/seata-server
seata_run_dir=$(mktemp -d)
cd "$seata_run_dir"
"$JAVA_HOME/bin/java" -Xms128m -Xmx384m \
  -Dloader.path="$SEATA_DIST/lib" \
  -Dlog.home="$seata_run_dir/logs" \
  -Dseata.metrics.enabled=false \
  -Dseata.transport.shutdown.wait=1 \
  -Dspring.config.location="$SEATA_DIST/conf/application.yml" \
  -Dlogging.config="$SEATA_DIST/conf/logback-spring.xml" \
  -jar "$SEATA_DIST/target/seata-server.jar" -p 38091 -m file
```

看到 `Server started, service listen port: 38091` 后保持该终端运行。实验客户端从本机的 `127.0.0.1:38091` 连接，协调器会选择主机地址写入 XID。2.6.0 的协议端口监听所有接口，实验应在受控的本地网络运行。[2.6.0 监听实现](https://github.com/apache/incubator-seata/blob/v2.6.0/core/src/main/java/org/apache/seata/core/rpc/netty/NettyServerBootstrap.java#L170-L195)

第二个终端使用 JDK 17 或 JDK 25，从仓库根目录运行集成测试。测试自动启动两个 PostgreSQL 17.12 实例，使用临时数据目录与端口，以普通用户运行。

```sh
./mvnw -B -ntp -f labs/seata-at-jdbc/pom.xml \
  -Dservice.default.grouplist=127.0.0.1:38091 clean verify
```

## 怎么验证

| 操作 | 检查订单与库存 |
| --- | --- |
| 初始状态 | 没有订单，库存 10。 |
| 订单 101 全局提交 | 订单 101 保留，库存降至 7。 |
| 订单 102 的两个库完成本地写入 | 查到订单 102 和库存 5，两个库都有同一 XID 的回滚日志。 |
| 人为触发业务失败并全局回滚 | 订单 102 被撤销，库存恢复为 7，该 XID 的两条回滚日志都清理，已提交的订单 101 保留。 |

2026-11-30 在 macOS 26.5 ARM64 上使用 Seata Server 2.6.0 和 PostgreSQL JDBC 42.7.14 实测。JDK 17 和 25 客户端均通过，日志中两次全局事务状态分别为 `Committed` 和 `Rollbacked`。SDK 使用文件配置。运行时可用上述业务结果和 Maven 的测试汇总确认成功。

试完后在第一个终端按 `Ctrl+C` 结束协调器。实验覆盖单协调器、一个 Java 应用和两个 PostgreSQL 数据源的提交与回滚。

## 官方资料

- [Apache Seata 2.6.0 发行记录](https://github.com/apache/incubator-seata/releases/tag/v2.6.0)
- [Apache Seata 官方 AT 示例](https://github.com/apache/incubator-seata-samples/tree/master/at-sample)
- [2.6.0 PostgreSQL undo_log](https://github.com/apache/incubator-seata/blob/v2.6.0/script/client/at/db/postgresql.sql) · [事务组映射](https://seata.apache.org/docs/user/txgroup/transaction-group/)
