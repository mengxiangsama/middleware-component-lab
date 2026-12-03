# Spring Framework 7 + JDBC 暂时写入失败后的事务重试

## 项目中解决什么问题

发货服务要为同一运单写入一条准备记录。数据库操作遇到暂时性故障时，可以回滚当次写入，再重试整个事务。业务校验已经失败时，调用方应直接收到失败。Spring Framework 7 内置的 `@Retryable` 可以筛选异常，`@Transactional` 管理每次写入的回滚和提交。

## 怎么一起用

1. 引入 `org.springframework:spring-context:7.1.0`、`org.springframework:spring-jdbc:7.1.0`。本例使用 H2 2.5.252 创建一张以运单号为主键的准备记录表。
2. 在配置类声明 `@EnableResilientMethods`、`@EnableTransactionManagement` 和 `JdbcTransactionManager`。由调用方通过 Spring Bean 代理执行写入方法。本实验的调用方在进入方法前没有开启事务，重试拦截器包在事务拦截器外层。
3. 写入方法同时声明 `@Transactional` 和 `@Retryable(includes = TransientDataAccessResourceException.class, maxRetries = 2, delay = 0)`。这里的两次重试指首轮失败后最多再执行两次，合计最多三次尝试。

实验在真实 JDBC 插入后注入指定的异常，并用事务完成回调记录每次提交或回滚，以便核对实际的数据库结果。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/spring-transactional-shipment-retry/pom.xml clean test
```

在 macOS ARM64、JDK 17.0.16 实测三个测试通过。

| 故障 | 实际插入次数 | 事务结果 | 数据库结果 |
| --- | ---: | --- | --- |
| 第一轮暂时失败 | 2 | 回滚、提交 | 运单 42 保留一条 `READY` |
| 业务异常 | 1 | 回滚 | 0 行，调用方收到原异常 |
| 每一轮暂时失败 | 3 | 三次回滚 | 0 行，调用方收到最后一次异常 |

参阅 [Spring Framework 7.1.0 发布说明](https://github.com/spring-projects/spring-framework/releases/tag/v7.1.0)、[Spring 重试与事务应用顺序](https://docs.spring.io/spring-framework/reference/core/resilience.html) 和 [Retryable 7.1.0 API](https://docs.spring.io/spring-framework/docs/7.1.0/javadoc-api/org/springframework/resilience/annotation/Retryable.html)。
