# Druid + MySQL 发货查询的 SQL 统计

## 在项目中解决什么问题

仓库后台按订单号查询未删除的发货记录。同一个查询会接收不同的订单号，SQL 的换行和大小写也可能随调用入口改变。Druid 的 `StatFilter` 能归并规范化后的 SQL，记录执行次数、失败次数和最大耗时。应用还可以观察连接借出与归还后的池状态。

在这个实验中，Java 通过 `PreparedStatement` 绑定订单号，Connector/J 把查询发给 MySQL，Druid 在 JDBC 连接池内记录执行统计。两笔查询各自返回正确的发货状态，共用一条统计。随后用 MySQL 的 `SLEEP` 触发可控的慢查询，检查独立的统计和阈值回调。[Druid Filter 配置](https://github.com/alibaba/druid/blob/master/doc/filter-guide.md) · [MySQL SLEEP](https://dev.mysql.com/doc/refman/8.4/en/miscellaneous-functions.html#function_sleep)

## 怎么使用

1. 为项目添加 `com.alibaba:druid:1.2.28` 和 `com.mysql:mysql-connector-j:26.10.0`，为 `DruidDataSource` 配置 JDBC URL、账号和连接池大小。业务查询通过这个数据源借用和归还连接。
2. 在池初始化前安装 `StatFilter`。对同结构 SQL 开启合并，设置项目自己的慢查询阈值。这里设为 500 ms 并关闭慢日志。

   ```java
   StatFilter stat = new StatFilter();
   stat.setMergeSql(true);
   stat.setSlowSqlMillis(500);
   stat.setLogSlowSql(false);
   pool.setProxyFilters(List.of(stat));
   ```

3. 用 `getSqlStatMap()` 观察规范化的 SQL 和执行统计。此处 `order_id` 使用绑定参数，固定条件 `deleted = 0` 在统计中也转换为占位符。项目里完全使用占位符的查询可以复用同一份 SQL 模板，使统计归组稳定。需要统计每次达到阈值的执行时，可在 `handleSlowSql` 回调中递增计数。[StatFilter 源码](https://github.com/alibaba/druid/blob/1.2.28/core/src/main/java/com/alibaba/druid/filter/stat/StatFilter.java)

连接池统计覆盖通过该池执行的 SQL。实验只输出 SQL 模板与数值指标。Druid 仍可能在内存统计中保留最近一次慢 SQL 的参数，导出时应选择所需字段。项目若使用 MyBatis，可让 Mapper 使用同一个数据源。

## 怎么运行和验证

需要 JDK 17+、Docker、OpenSSL，以及可下载镜像和 Maven 依赖的网络。在仓库根目录运行以下命令。

```sh
sh labs/druid-mysql-stat/verify.sh
```

脚本用固定镜像摘要启动 MySQL 8.4.13，分配回环临时端口和随机实验口令，执行 Java 集成测试后删除容器和匿名数据卷。测试在独立 MySQL 中创建两笔发货记录。该回环实验使用临时 JDBC 连接参数，项目部署应按环境配置 TLS 和认证。[MySQL 官方镜像](https://hub.docker.com/_/mysql)

| 阶段 | 核对结果 |
| --- | --- |
| 用各自的 SQL 格式和绑定参数查询两笔订单 | 各返回 `READY` 和 `SHIPPED`。一个查询模板累计成功两次，失败零次，慢查询回调零次。 |
| 执行 `SELECT SLEEP(0.75)` | MySQL 返回 0，延迟语句独立计一次成功，实测最大执行耗时达 500 ms 阈值，慢查询回调计一次。 |
| 关闭语句、结果集和 JDBC 连接 | 已借出连接数回到 0，池中有一条空闲连接。 |

2026-12-03 在 macOS ARM64、JDK 17.0.16、Docker Engine 27.3.1、Druid 1.2.28、Connector/J 26.10.0 和 MySQL 8.4.13 上实测通过。发货查询模板为 `SELECT status FROM shipments WHERE order_id = ? AND deleted = ?`，成功执行 2 次。延迟查询记录 755 ms，回调计数为 1。归还连接后，池状态为 `active=0 idle=1`。

[集成测试](src/test/java/io/github/middlewarelab/druid/ShipmentSqlStatTest.java) · [Druid 1.2.28 发布说明](https://github.com/alibaba/druid/releases/tag/1.2.28) · [Connector/J 26.10.0 发布说明](https://dev.mysql.com/doc/relnotes/connector-j/en/news-26-10-0.html)
