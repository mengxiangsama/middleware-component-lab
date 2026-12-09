# MySQL → ClickHouse：价格精度已经丢了，扩列不会恢复

**解决什么业务问题？** 卡价变动原本是 0.0098，分析库里却显示 0 或 0.01。需要先判断缺的是前后价格、独立变动额，还是只是查询展示。

**建议怎么使用？** 对同一事件核对 MySQL、ClickHouse 表与真实数据类型。对原本独立存储的变动额原样传输，不用已经四舍五入的前后价格重算。确有可信四位小数源时，逐列定范围，先回填影子表对账；只有二位旧值时，保留事实并标记旧精度，补零不是恢复。

## 接入和核对

1. 用只读元数据先看实际列和单位。MySQL 可在 `information_schema.COLUMNS` 查 `COLUMN_TYPE`、`NUMERIC_PRECISION` 和 `NUMERIC_SCALE`；ClickHouse 查 `system.columns` 的 `table,name,type`。如果入口是 Distributed，同时辨认真正存储数据的 shard-local 表并核对各分片，不只改入口；不要假定所有引擎都支持 `FINAL`。确认 `price_change` 是金额、比例还是其他单位，不把所有列一律加宽。
2. 在同步或回填入口使用固定小数或文本绑定；比如 Java 用 `BigDecimal` 读取和传递，而不是 `double`。安装 [测试表结构](schema.sql) 后，[验证程序](check_price.py) 由 PyMySQL 取 MySQL Decimal，再以文本参数送入单节点 ClickHouse。写入前校验符号、最大绝对值和小数位；小数位从 2 改 4 也要保持必要的整数位。比如原 `Decimal(10,2)` 有 8 位整数；`Decimal(10,4)` 只剩 6 位，若仍需 8 位则用 `Decimal(12,4)`。
3. 按同一事件 ID 和同一版本对比原始值、变动额、是否能从可信源补齐。先复核已知四位小数的小样和旧范围内的大金额，再考虑切换。生产并发写入时另定水位、双写/补写及回退策略；本例不提供线上迁移脚本。

```sh
sh labs/mysql-clickhouse-card-price/verify.sh
```

需要非 root Linux x86_64、Python 3 与 pip、curl、dpkg-deb、tar 和 SHA 校验工具。脚本拉取固定发行包，在隔离的回环实例运行，无 Docker，退出删除测试数据与依赖。

| 合成输入和路线 | 前价 → 后价 | 已存变动额 / 重新相减 |
| --- | --- | --- |
| 精确源先按试验中的 ClickHouse 文本转换截至二位，再扩原表 | 12.3400 → 12.3400 | 0 / 0 |
| 只拿到 MySQL 两位端点、四位变动额，原样复制 | 12.34 → 12.35 | 0.0098 / 0.0100 |
| 从可信四位源回填，端点用 `Decimal(12,4)` | 12.3401 → 12.3499 | 0.0098 / 0.0098 |

宽列同时保住 99,999,999.9900，旧整数范围没有因增加小数位被压缩。MySQL 二位列的取整与本实验中指定的 ClickHouse 文本截断不是同一规则；不能把本例当作某个 CDC 或 BI 的实际转换证据。若没有可信的四位来源，不能反推两端或靠改列“修好”差值。

2026-12-10，托管 Debian 13 Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB/TLS → ClickHouse Server 22.8.5.29 回环 HTTP / 本地 MergeTree。未测 Distributed、ReplicatedMergeTree、生产迁移、实际 CDC、Java driver、并发、权限和 Quick BI；旧版本仅用于隔离兼容复现。

参考：[MySQL 定点类型](https://dev.mysql.com/doc/refman/8.0/en/fixed-point-types.html) · [MySQL 取整](https://dev.mysql.com/doc/refman/8.0/en/precision-math-rounding.html) · [ClickHouse Decimal](https://clickhouse.com/docs/sql-reference/data-types/decimal) · [22.8.5.29 官方发行](https://github.com/ClickHouse/ClickHouse/releases/tag/v22.8.5.29-lts)。
