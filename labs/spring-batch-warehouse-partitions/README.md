# Spring Batch + H2 按仓库并行汇总发货费用

## 项目中解决什么问题

日结作业要分别统计东仓、北仓和西仓的发货单数和运费。每个仓库的数据范围可以通过仓库编号划开。Spring Batch 让管理步骤为每个仓库建立子步骤，并用本机线程执行。H2 保存汇总行和各子步骤的执行记录。

## 怎么一起用

1. 加入 `org.springframework.batch:spring-batch-core:6.1.0`、`org.springframework:spring-jdbc:7.1.0` 和 `com.h2database:h2:2.5.252`。用 `@EnableBatchProcessing` 和 `@EnableJdbcJobRepository` 启用 JDBC 作业仓库，执行框架自带的 `schema-h2.sql` 初始化元数据表。
2. `Partitioner` 为清单中的三个仓库分别生成有名称的 `ExecutionContext`，其中保存 `warehouse`。管理步骤配置 `partitioner`、`step` 和 `taskExecutor`，线程池同时执行三个子步骤。
3. 每个子步骤从自己的上下文读取 `warehouse`，在 SQL 中用 `WHERE warehouse = ?` 限定数据范围，再写入一条仓库汇总。样例用整数分保存金额，有仓库当天没有发货单时也写入一条零值行。

实验的三个子步骤先在带超时的屏障处会合，再同时进入各自的汇总逻辑。测试还从 H2 查询管理步骤与三个子步骤的状态，并通过 JDBC `JobRepository` 重新读取每个子步骤的仓库上下文。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/spring-batch-warehouse-partitions/pom.xml clean test
```

在 macOS ARM64、JDK 17.0.16、Spring Batch 6.1.0 实测通过。三个子步骤在不同线程执行，作业及四条步骤记录都为 `COMPLETED`。

| 仓库 | 发货单数 | 运费合计（分） |
| --- | ---: | ---: |
| east | 2 | 1500 |
| north | 0 | 0 |
| west | 1 | 2000 |

参阅 [Spring Batch 6.1.0 发布说明](https://github.com/spring-projects/spring-batch/releases/tag/v6.1.0)、[本地分区](https://docs.spring.io/spring-batch/reference/scalability.html) 和 [JDBC JobRepository 配置](https://docs.spring.io/spring-batch/reference/job/configuring-repository.html)。
