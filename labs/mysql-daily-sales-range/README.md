# MySQL 实付日报：北京时间归日和扫描范围要分开检查

**解决什么？** 11 月 30 日 23:59:59 的 7 元、12 月 1 日 00:00 的 11 元、08:00 的 13 元，正确分别归 7 元和 24 元。按 UTC 秒数 `epoch - MOD(epoch, 86400)` 截断的结果却是 18 元和 13 元，因为切日实际发生在北京时间 08:00。会话已设为 +08:00，仍不会把分桶切点搬回零点。

**怎么用？** 在应用内算业务日对应的 UTC 起止，把原始 Unix 秒的半开范围绑定到 [日报 SQL](daily.sql)。过滤后，用显式时区转换算分组日期，不依赖 MySQL 当前会话时区。最后左连日期维度补空。示例仅适用现代北京时间（+08:00），使用 UTC Unix 秒；其他时区、DST 和毫秒时间戳须保持存储单位与日期转换一致。

例如 Java 用两个本地日期（`untilDay` 不含）：

```java
var zone = java.time.ZoneId.of("Asia/Shanghai");
long from = fromDay.atStartOfDay(zone).toEpochSecond();
long until = untilDay.atStartOfDay(zone).toEpochSecond();
// 用参数绑定 from、until 给原始秒字段的 >=、<；再绑定两个本地日期给 date_dim。
```

日报示例的单表来源是 [支付事实与日期表](schema.sql)，只纳入 PAID，实际项目先确认付款时间而非订单创建时间；这里是毛实付额，不是扣退款后的净额。只有已知来源完整的日期才将空汇总认作 0。若需对选定区间算「全站第一次付费」，不可把日期条件提前到用于认定首付的历史输入，见[首付场景](../../docs/scenarios/first-payment-cohort.md)。

## 运行

非 root Linux x86_64、Python 3/pip、系统时区数据、curl、dpkg-deb、sha256sum。脚本校验并使用隔离的 MySQL 8.0.46、libaio 和 PyMySQL 1.1.2；只启动回环实例。可通过 `LAB_MYSQL_ROOT`、`LAB_LIBAIO_DIR`、`LAB_PYMYSQL_DIR` 复用对应已解包依赖。

```sh
sh labs/mysql-daily-sales-range/verify.sh
```

## 实际执行计划

[测试脚本](verify_daily.py)先用真库核对金额与日界线，再在相同索引 `(status, paid_epoch_s)` 及同一半开统计区间下比较两个 SUM。一个把日期函数放进时间列的过滤，另一个直接对原始列做范围过滤；两者均得 ¥31，避免用错误查询冒充优化基线。默认配置下，`EXPLAIN FORMAT=JSON` 显示原始秒范围使用索引的状态和时间两列；日期函数过滤仍能按状态用索引，但不把时间当索引界限。MySQL 默认索引条件下推（ICP）时，`EXPLAIN ANALYZE` 里的 3 行可能是存储引擎已经筛过后才返回的，不能理解成只检查了 3 个索引条目。为了看清输入，示例只在该测试连接上对两种查询关闭 ICP：原始范围迭代器返回 **3 行**，按状态查找再算日期的迭代器返回 **18005 行**给 SQL 过滤，同为 ¥31。这是诊断对照，不建议在生产关掉 ICP。日期计算仍可留在过滤后的分组中；这不保证避免排序或临时表。

实测为 2026-12-10，托管 Debian 13 x86_64、CPython 3.12.16、MySQL 8.0.46 InnoDB/TLS、PyMySQL 1.1.2。旧公式即便用 +08:00 会话仍归 ¥18/¥13；正确 SQL 在 +08:00、+00:00、-05:00 三个会话均为 11 月 30 日 1 笔 ¥7，12 月 1 日 2 笔 ¥24，12 月 2 日 0 笔 ¥0；区间前一秒、恰在结束零点及未付订单不进入。

选择性日期范围的估计和执行，取决于表统计、索引列顺序、数据倾斜和日期长度。本例不做基准测试，不给生产提速倍数，不验证支付渠道、实际 Quick BI 数据集、生产索引迁移、大范围、多时区历史或退款。

官方资料：[MySQL 日期与时间函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html) · [范围优化](https://dev.mysql.com/doc/refman/8.0/en/range-optimization.html) · [索引条件下推](https://dev.mysql.com/doc/refman/8.0/en/index-condition-pushdown-optimization.html) · [EXPLAIN](https://dev.mysql.com/doc/refman/8.0/en/explain.html)
