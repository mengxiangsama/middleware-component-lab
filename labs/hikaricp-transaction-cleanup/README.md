# HikariCP + H2 归还连接时清理未提交发货账单

## 项目中解决什么问题

发货计费服务写入一笔账单后，可能在提交前退出。这条 JDBC 连接归还 HikariCP 后，下一次借用仍可能使用同一个数据库会话。用本例可以确认未提交写入已回滚、自动提交恢复到连接池的配置值，以及显式提交的账单在归还后仍可读取。

## 怎么一起用

1. 在 Java 应用中用 `com.zaxxer:HikariCP:7.1.0` 管理 JDBC 连接。本例用 `com.h2database:h2:2.5.252` 作为进程内数据库，并把 `maximumPoolSize` 设为 1、`autoCommit` 设为 `true`。单连接配置让测试能三次借用同一个 H2 会话。
2. 从数据源借连接，用 `try-with-resources` 归还。对于手动事务，用 `setAutoCommit(false)` 开启事务控制，在业务成功时显式 `commit()`，捕获业务或 SQL 异常后显式 `rollback()`。普通 JDBC 对仍有活动事务时直接关闭连接的结果交给实现决定。 [JDK 17 Connection.close 文档](https://docs.oracle.com/en/java/javase/17/docs/api/java.sql/java/sql/Connection.html#close())
3. 账单表将运单编号设为主键。一张运单录入一笔账单时，主键约束可拒绝同号重复写入。调用方可按业务处理重复键错误。

测试第一段故意省略 `commit()` 和 `rollback()`，观察 HikariCP 清理路径。7.1.0 的代理归还前会回滚它跟踪的未提交事务，再按池配置恢复自动提交等连接状态。 [HikariCP 7.1.0 连接关闭源码](https://github.com/brettwooldridge/HikariCP/blob/HikariCP-7.1.0/src/main/java/com/zaxxer/hikari/pool/ProxyConnection.java#L241-L269) · [连接状态恢复源码](https://github.com/brettwooldridge/HikariCP/blob/HikariCP-7.1.0/src/main/java/com/zaxxer/hikari/pool/PoolBase.java#L210-L225)

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/hikaricp-transaction-cleanup/pom.xml clean test
```

在 macOS ARM64、OpenJDK 17.0.16、HikariCP 7.1.0 和 H2 2.5.252 实测。测试用 H2 的 `SELECT SESSION_ID()` 核对三次借用的会话编号相同。

| 操作 | 查到的结果 |
| --- | --- |
| 写入 `SHP-42`、1,250 分，归还前未提交 | 写入连接自己能查到该行 |
| 重新借用连接 | 同一会话，`autoCommit=true`，账单表 0 行 |
| 重试写入同单号、1,600 分并显式提交，再次归还和借用 | 同一会话，`autoCommit=true`，只有 1,600 分这笔账单 |
| 再插入同单号、1,800 分 | H2 返回 `SQLSTATE 23505`，账单仍只有原来已提交的一行 |

参阅 [HikariCP 连接池配置](https://github.com/brettwooldridge/HikariCP/tree/HikariCP-7.1.0#frequently-used) 和 [H2 2.5.252 发布说明](https://github.com/h2database/h2database/releases/tag/version-2.5.252)。
