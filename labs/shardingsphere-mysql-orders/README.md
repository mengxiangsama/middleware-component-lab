# ShardingSphere-JDBC 按订单号路由 MySQL 分表

## 在项目中解决什么问题

订单详情已知订单号时，可以用它定位一张物理表。应用通过 JDBC 对逻辑表 `t_order` 读写，ShardingSphere 按规则把 SQL 改写到相应物理表，MySQL 执行实际 SQL。后台按状态筛选时，条件覆盖多个分片，ShardingSphere 会分别查询并合并结果。[分片路由](https://shardingsphere.apache.org/document/5.5.3/en/reference/sharding/route/)

## 怎么使用

1. 在 MySQL 中用 [schema.sql](schema.sql) 创建结构一致的 `t_order_0`、`t_order_1`。两张表各自以 `order_id` 为主键，实验由调用方提供订单号。
2. 引入 [pom.xml](pom.xml) 中的 ShardingSphere-JDBC 5.5.3、MySQL Connector/J 和所需 SPI 插件。本例显式加入 MySQL 方言、分片功能、HikariCP、内存配置仓库及简单授权插件。[5.5.3 可选插件](https://shardingsphere.apache.org/document/5.5.3/en/user-manual/shardingsphere-jdbc/optional-plugins/)
3. 配置 [sharding.yaml](src/test/resources/sharding.yaml)。数据源 `orders` 指向 MySQL，`actualDataNodes` 列出两张物理表。以 `order_id` 为分片键，用 `t_order_$->{order_id % 2}` 计算表名。实验代码填入本机端口和临时凭据，再用 `YamlShardingSphereDataSourceFactory` 创建 JDBC `DataSource`。[YAML 分片配置](https://shardingsphere.apache.org/document/5.5.3/en/user-manual/shardingsphere-jdbc/yaml-config/rules/sharding/) · [INLINE 算法](https://shardingsphere.apache.org/document/5.5.3/en/user-manual/common-config/builtin-algorithm/sharding/#inline-sharding-algorithm)
4. 从该 DataSource 获取连接，以参数绑定的 SQL 操作逻辑表。用 MyBatis 时，让订单 Mapper 使用同一个 DataSource，并在订单详情查询中保留 `order_id` 条件。

```sql
INSERT INTO t_order (order_id, order_status) VALUES (?, ?);
SELECT order_id, order_status FROM t_order WHERE order_id = ?;
SELECT order_id, order_status FROM t_order WHERE order_status = ? ORDER BY order_id;
```

## 怎么运行和验证

需要 JDK 17、Python 3 和 Docker。从仓库根目录执行。脚本启动固定镜像摘要的 MySQL 8.4.13，在环回地址动态映射端口。结束时会移除临时容器和匿名数据卷。

```sh
python3 labs/shardingsphere-mysql-orders/verify.py
```

| 业务操作 | 校验结果 |
| --- | --- |
| 从逻辑表写入两个新订单 | 直连 MySQL 查询，1001 只在 `t_order_1`，1002 只在 `t_order_0`。 |
| 分别按订单号查询 | 读取对应订单和状态，MySQL 对每次请求只收到一条指向对应分表的 SELECT。 |
| 只按 `NEW` 状态查询 | MySQL 收到对两张分表的查询，应用得到按订单号排序的两个结果。 |

路由验证读取临时容器的 `mysql.general_log`，把数据库实际收到的 SQL 与每次逻辑查询对应起来。日志由脚本用实验管理员账号读取，应用账号只连接测试数据库。[MySQL 通用查询日志](https://dev.mysql.com/doc/refman/8.4/en/query-log.html)

2026-12-03 在 macOS 26.5 ARM64、OpenJDK 17.0.16、Docker Engine 27.3.1 上验证通过。ShardingSphere-JDBC 5.5.3 搭配 HikariCP 6.3.3、Connector/J 9.7.0 和 MySQL 8.4.13。一个 JUnit 用例通过，MySQL 接收的查询如下。

```sql
SELECT order_id, order_status FROM t_order_1 WHERE order_id = 1001;
SELECT order_id, order_status FROM t_order_0 WHERE order_id = 1002;
SELECT order_id, order_status FROM t_order_0 WHERE order_status = 'NEW' ORDER BY order_id;
SELECT order_id, order_status FROM t_order_1 WHERE order_status = 'NEW' ORDER BY order_id;
```

实验验证范围为一个 MySQL 实例、两个实体表和三类订单查询。线上按状态做列表前，应结合实际分片数核对每次请求访问的分片。改变取模规则也会改变旧订单的定位，需要一并规划已有数据的迁移。[ShardingSphere 分片约束](https://shardingsphere.apache.org/document/5.5.3/en/features/sharding/limitation/)
