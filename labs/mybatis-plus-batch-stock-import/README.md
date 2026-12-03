# MyBatis-Plus + Spring Boot 整批提交仓库期初库存

## 在项目中解决什么问题

仓库首次从导入文件新增 SKU 库存。文件里某一行重复使用已有 SKU 时，仓库需要修正源文件并重新导入。MyBatis-Plus `MybatisBatch` 通过批量执行减少逐条交互，Spring 的 `TransactionTemplate` 控制整次导入的提交或回滚。数据库的 SKU 唯一约束拦截重复数据，本例用 H2 实际执行和复读。[MyBatis-Plus 批量操作](https://baomidou.com/guides/batch-operation/)

## 怎么使用

1. Spring Boot 4 项目引入 `com.baomidou:mybatis-plus-spring-boot4-starter:3.5.19`，为库存表建立主键和 `UNIQUE (sku)`。本例接收已经解析并校验的库存行，`StockMapper` 使用 `BaseMapper.insert`。[Maven 依赖](pom.xml) · [表结构](src/test/resources/schema.sql)
2. 在同一个 `TransactionTemplate` 回调里调用 `new MybatisBatch<>(sqlSessionFactory, rows, 2).execute(false, insert)`，其中 `insert` 用 `new MybatisBatch.Method<StockRow>(StockMapper.class).insert()` 获取。MyBatis-Plus 使用 `ExecutorType.BATCH`，按配置的每组两条触发 `flushStatements()`。Spring 事务管理器与 `SqlSessionFactory` 必须使用同一个数据源，分次 flush 的写入才能一起提交。[导入代码](src/main/java/io/github/middlewarelab/mybatisbatch/StockBatchImporter.java) · [批量实现源码](https://github.com/baomidou/mybatis-plus/blob/v3.5.19/mybatis-plus-core/src/main/java/com/baomidou/mybatisplus/core/batch/MybatisBatch.java) · [MyBatis-Spring 事务](https://mybatis.org/spring/transactions.html)
3. 返回的 `BatchResult` 可检查每次 flush 的 JDBC 更新计数。遇到唯一约束异常，让异常退出事务回调，Spring 回滚这一事务里的所有写入。调用方可在事务外向运营返回哪一种校验失败，再决定是否重新导入。[批量操作的事务示例](https://baomidou.com/guides/batch-operation/#事务处理示例)

## 怎么运行和验证

准备 JDK 17 和可下载 Maven 依赖的网络。从仓库根目录执行。

```sh
./mvnw -B -ntp -f labs/mybatis-plus-batch-stock-import/pom.xml clean test
```

| 场景 | 独立 JDBC 连接核对结果 |
| --- | --- |
| 三条合法记录依次 flush，JDBC 更新计数为 `[1, 1]` 和 `[1]` | 写事务内查到 3 条时，另一连接仍读到 0 条。事务提交后，另一连接读到 `TRIPOD`、`LAMP`、`BAG` 三条。 |
| 第二次导入，第二个 flush 的第二条重复使用 `TRIPOD` | H2 返回 `SQLState=23505`，该 flush 的 JDBC 计数是 `[1, -3]`，`-3` 表示其中一条写入失败。 |
| 回滚后再次查询 | 本次待导入 ID `201` 到 `205` 均不存在，第一个 flush 中的两条也被回滚。库里仍只有原三条，其中 `TRIPOD` 数量为 `7`。 |

本例覆盖一个导入请求内的批量刷新与事务边界。需要保存大文件导入进度和断点时，可参考[Spring Batch + H2 分批提交与恢复](../spring-batch-chunk-restart/README.md)。换成其他数据库驱动时，用目标数据库重新验证失败批次与更新计数。[H2 2.5.252](https://github.com/h2database/h2database/releases/tag/version-2.5.252)

2026-12-03 在 macOS 26.5 ARM64、JDK 17.0.16、Spring Boot 4.2.0、MyBatis-Plus 3.5.19 和 H2 2.5.252 上实测。提交前后的独立连接读数和回滚后的三条原记录均通过断言。[MyBatis-Plus 3.5.19](https://github.com/baomidou/mybatis-plus/releases/tag/v3.5.19)
