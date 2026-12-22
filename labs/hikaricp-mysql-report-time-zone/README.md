# HikariCP + MySQL：用固定时区连接池算北京时间实收

**解决什么问题？** 新客实收报表和旧导出共用池。旧导出临时执行 `SET SESSION time_zone = '+08:00'`，事务回滚、JDBC 连接也归还了，但下一个报表借到同一物理会话，UTC 窗口被按北京时间再次解释。测试中都是两笔付款，合计却从 130 分变成 100 分。

**怎么使用？** 报表的数据源固定为 UTC 会话，禁止调用方临时改会话时区。日期先按业务时区算出两个边界，再转成 UTC，按 `paid_at >= ? AND paid_at < ?` 查询 `TIMESTAMP`。确实不能改造的旧导出使用独立数据源；上线前在连接预算里算上两边的池上限。

1. Java 加 `com.zaxxer:HikariCP:7.1.0`、`com.mysql:mysql-connector-j:8.4.0`。建报表池时用 `cfg.setConnectionInitSql("SET SESSION time_zone = '+00:00'")`，把报表 DAO 明确接到这个池；旧导出另起一个池，初始值为 `+08:00`。Spring Boot 单池的对应属性是 `spring.datasource.hikari.connection-init-sql`；双池要分别配置和注入数据源。本轮未跑 Spring。
2. Java 用 `day.atStartOfDay(ZoneId.of("Asia/Shanghai"))` 和 `day.plusDays(1).atStartOfDay(...)` 得到业务半开窗口，再转 UTC。2026-12-22 的 UTC 窗口是 `[2026-12-21 16:00:00, 2026-12-22 16:00:00)`。例程向预处理语句绑定字符串，在服务端会话时区解释，未验证其他 JDBC 日期类型映射。
3. 在执行并发布报表前，从**将执行查询的同一连接**核对 `@@session.time_zone`。值不是 `+00:00` 就拒出报表并排查；不能把异常当作零实收。该检查负责发现污染，不负责清理。 `connectionInitSql` 只在创建物理连接时执行，不能替代业务限制。如果两条路径都能改造，首选单个固定 UTC 池：把旧导出的显示转换移到应用层，省掉第二组连接。本轮测试的是共享池反例、拒出保护与双池隔离。

[HikariCP 官方配置](https://github.com/brettwooldridge/HikariCP/blob/HikariCP-7.1.0/README.md#infrequently-used) · [HikariCP 7.1.0 归还逻辑](https://github.com/brettwooldridge/HikariCP/blob/HikariCP-7.1.0/src/main/java/com/zaxxer/hikari/pool/ProxyConnection.java) · [MySQL 会话时区与 TIMESTAMP](https://dev.mysql.com/doc/refman/8.0/en/time-zone-support.html)

## 运行和核对

从仓库根目录在非 root Linux x86_64、JDK 21、Python 3 和 `curl`、`dpkg-deb` 可用的环境运行：

```sh
sh labs/hikaricp-mysql-report-time-zone/verify.sh
```

脚本校验 JAR 和 MySQL 资产，启动一套仅监听本机的 MySQL 8.0.46；使用独立目录，不改系统时区、不需要 Docker。2026-12-22 在 Linux x86_64 用 HikariCP 7.1.0、Connector/J 8.4.0 和 JDK 21 实测：

| 核对 | 结果 |
| --- | --- |
| UTC 报表对照：开始前 1 秒、恰在开始、结束前 1 秒、恰在结束 | 只计边界内第 2、3 笔，70 + 60 = 130 分 |
| 共用物理连接，旧导出改时区、插入后回滚 | 测试写入已回滚、自动提交恢复；连接 ID 不变，但会话仍为 +08:00 |
| 不检查时区而重用原 SQL 窗口 | 错把第 1、2 笔算入，两笔仍在，金额变成 100 分 |
| 同一借用连接检查时区 / 分隔 UTC 报表和旧导出 | 前者拒出；后者在导出前后都为 130 分，物理会话不同 |

只验证一个合成支付来源的 `TIMESTAMP` 时间窗口，不验证完整 LTV、双源封账、其他 JDBC 日期绑定、生产报表、索引执行计划或连接容量。已有 [HikariCP + H2 事务清理](../hikaricp-transaction-cleanup/README.md) 说明事务回滚与自动提交恢复，不覆盖 MySQL SQL 会话变量。
