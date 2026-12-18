# MySQL Connector/J：同连接回读一致，销售时间仍可能串日

## 这个组件在项目中解决什么问题

12 月 2 日北京时间零点到账 ¥12.50。从 Java 写入 MySQL `TIMESTAMP(3)` 后，用原连接回读 Java 对象仍是预期时刻，但另一个报表连接把钱算进了前一天。根因是驱动按 UTC 转换，数据库会话却按 +08:00 解释写入和读出；同一错误恰好在来回时抵消。

## 怎么使用

1. 瞬时事实用清楚的类型。本例用 Java `Instant`、`Timestamp.from(instant)` 和 MySQL `TIMESTAMP(3)`，不拿无时区的 `LocalDateTime` 表示绝对时刻。若旧表采用约定为 UTC 的 `DATETIME`，先核对其写读协议，不能直接照搬此配置或批量加减 8 小时。
2. 本例要求连接驱动和实际 MySQL 会话一致为 UTC。给 Connector/J 8.4.0 的 JDBC URL 添加：

   ```text
   connectionTimeZone=%2B00:00&forceConnectionTimeZoneToSession=true&preserveInstants=true
   ```

   这是 URL 参数形式，正号要编码；使用属性对象时值是 `+00:00`。数据库会话时区可能影响 `NOW()` 与同连接既有 SQL，上线前核对这些用法。在池化环境确认每条会话没有被其它 SQL 改回；只检查驱动配置或同连接回读不够。
3. 日报按业务时区生成日界，再转换成 UTC 瞬间绑定参数。北京时间当天零点到次日零点是半开区间 `paid_at >= ? AND paid_at < ?`。以独立已知正确时区的连接查存储时刻，以及前、当前、次日金额；不要只对三个日期的总金额，也不要根据一个报表的误差盲目修历史数据。

依赖 `com.mysql:mysql-connector-j:8.4.0`，运行环境 Linux x86_64 非 root、JDK 21、Python 3、curl、dpkg-deb、下载网络：

```sh
sh labs/mysql-jdbc-sales-timezone/verify.sh
```

[Java 绑定与 SQL](Verify.java)通过[夹具](verify.py)连独立 MySQL，夹具只在自己的实例把默认会话设为 +08:00。Debian 13.7 x86_64、JDK 21.0.13.1、MySQL 8.0.46、Connector/J 8.4.0：

| 对照 | 实际结果 |
| --- | --- |
| 驱动 UTC、会话 +08:00 | 原连接回读匹配；正确 UTC 连接看到早 8 小时，日报前一天 ¥12.50、当天 0 |
| 两边 UTC | 当天零点 ¥12.50；前一毫秒 ¥0.70 留在前一天；次日零点 ¥0.90 不进入当天 |

仅验证 MySQL 单机实际 JDBC `TIMESTAMP(3)`；未验证生产连接池参数、MyBatis、读副本、夏令时、旧数据修复或真实账单。生产连接应验证服务端证书身份；回环夹具 TLS 只做隔离。

参考：[Connector/J 时区属性](https://dev.mysql.com/doc/connector-j/en/connector-j-connp-props-datetime-types-processing.html) · [保存绝对时刻](https://dev.mysql.com/doc/connector-j/en/connector-j-time-instants.html) · [Connector/J 测试](https://github.com/mysql/mysql-connector-j/blob/8.4.0/src/test/java/testsuite/simple/DateTimeTest.java)。
