# Jdbi SQL Object + H2 在同一事务写订单和审计

## 在项目中解决什么问题

发货服务创建订单时，要同时记录本次请求的审计日志。假如重试复用了已有请求号，审计表会拒绝重复写入。订单创建和审计各用一个 DAO 时，服务把两个 DAO 绑定到同一个 Jdbi `Handle`，让它们共享一次数据库事务。H2 的主键约束决定审计写入能否通过。[Jdbi 托管事务](https://jdbi.org/releases/3.55.0/#_managed_transactions)

## 怎么使用

1. 引入 `org.jdbi:jdbi3-sqlobject:3.55.0` 和数据库驱动。创建 `Jdbi` 后安装 `SqlObjectPlugin`。用 DAO 接口上的 `@SqlUpdate` 定义 SQL，`@Bind("orderId")` 等注解把 Java 参数绑定到 `:orderId` 等命名占位符。[Maven 依赖](pom.xml) · [命名参数](https://jdbi.org/releases/3.55.0/#_named_arguments)
2. 由订单服务调用 `jdbi.inTransaction(handle -> { ... })`。在回调内分别用 `handle.attach(ShipmentOrderDao.class)` 和 `handle.attach(ShipmentAuditDao.class)` 取得两个 DAO，先写订单，再写审计。正常返回时一起提交。审计写入报错时，让异常退出回调，使 Jdbi 回滚本次事务。[订单服务](src/main/java/io/github/middlewarelab/jdbi/ShipmentOrders.java) · [Jdbi SQL Objects](https://jdbi.org/releases/3.55.0/#_sql_objects)
3. 对照实验从同一 Jdbi 实例分别创建两个 `onDemand()` 代理，并在事务回调外调用一次订单 DAO 和一次审计 DAO。这个 H2 数据源默认自动提交，两次顶层调用各自管理 Handle。第二次写入失败后，第一次的订单已经提交。[扩展对象的 Handle 生命周期](https://jdbi.org/releases/3.55.0/#_handle_lifecycle_for_extensions)

## 怎么运行和验证

准备 JDK 17 和可下载 Maven 依赖的网络。从仓库根目录执行。[Jdbi 的 Java 版本要求](https://jdbi.org/releases/3.55.0/#_jvm_version_compatibility)

```sh
./mvnw -B -ntp -f labs/jdbi-order-transaction/pom.xml clean test
```

JUnit 在临时目录创建 H2 文件库，按顺序运行三个场景。每一步用独立 JDBC 连接核对事务后的订单和审计内容。[数据库表](src/test/resources/schema.sql) · [集成测试](src/test/java/io/github/middlewarelab/jdbi/ShipmentOrderTransactionTest.java)

| 场景 | 数据库复读结果 |
| --- | --- |
| 同一个 Handle 创建 `order-100` 并写入 `request-100` 的审计 | 一条 east 订单和一条 `ORDER_CREATED` 审计都提交。 |
| 同一个 Handle 创建 `order-101`，审计复用 `request-100` | H2 返回 `SQLState=23505`。`order-101` 回滚，库里仍是原订单和原审计。 |
| 两个独立的 `onDemand()` 调用创建 `order-102`，审计复用 `request-100` | 审计同样失败。`order-102` 仍存在，审计表仍只有 `order-100` 的原记录。 |

2026-12-03 在 macOS 26.5 ARM64、JDK 17.0.16、Jdbi 3.55.0 和 H2 2.5.252 上实测。最终订单表有 `order-100` 和对照组的 `order-102`，审计表只有 `request-100` 对应的原记录。[Jdbi 3.55.0](https://github.com/jdbi/jdbi/releases/tag/v3.55.0) · [H2 2.5.252](https://github.com/h2database/h2database/releases/tag/version-2.5.252)
