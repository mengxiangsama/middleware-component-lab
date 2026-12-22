# PyArrow + DuckDB：合并新旧 Parquet 前，先统一支付时间语义

**解决什么问题？** 旧支付导出的字段是北京时间墙钟，不带时区；新导出保存 UTC 时刻。两列都叫 `paid_at`，按名字合并可以成功，但会把部分实收错放到隔日。示例全期仍是 2,200 分，12 月 22 日却从 1,700 分错成 700 分。

**怎么使用？** 导出端用 PyArrow 把旧文件的 `timestamp("us")` 和新文件的 `timestamp("us", tz="UTC")` 明确区分。对账端在读取前核对文件来源契约和类型。DuckDB 先分别解释时间，再合并，同一个时刻显式转为北京时间后取日期。

1. 来源批准清单为每组文件声明格式。旧源声明「按北京时间写出的墙钟」才可用上海时区解释；单靠无时区类型无法辨认它到底是北京、UTC 还是当地时间。未知格式、同名异义或类型不符时拒绝出新版，回到导出者核对。校验与读取应针对同一份不可变文件，示例不模拟原地换文件。
2. 拆成两路。先绑定已核验的文件，再在同一个 DuckDB 本地作业执行 [示例聚合](check.py)。只对旧文件调用 `timezone('Asia/Shanghai', paid_at)`，把北京时间墙钟解释成时刻；新文件已是时刻，不再解释一次。两路统一后才合并。示例四笔是互斥付款，真实两路有重叠时还需要按付款身份去重。
3. 后续按 `CAST(timezone('Asia/Shanghai', instant) AS DATE)` 归日，同时核对笔数和金额，不能仅比较全期金额。长期更简单的方案是统一产出有明确时刻语义的数据契约，并保留适配旧文件的只读过程。

```sql
SELECT timezone('Asia/Shanghai', paid_at) AS instant, cents
FROM read_parquet(?)
UNION ALL
SELECT paid_at AS instant, cents
FROM read_parquet(?)
```

[Arrow timestamp 类型](https://arrow.apache.org/docs/python/generated/pyarrow.timestamp.html) · [Parquet 时间逻辑类型](https://github.com/apache/parquet-format/blob/master/LogicalTypes.md#timestamp) · [DuckDB 时间类型](https://duckdb.org/docs/stable/sql/data_types/timestamp) · [DuckDB timezone 函数](https://duckdb.org/docs/stable/sql/functions/timestamptz)

## 运行与核对

在仓库根用 Python 3.12+ 和 pip 运行：

```sh
sh labs/arrow-duckdb-payment-day/verify.sh
```

2026-12-22，云端 Linux x86_64、Python 3.12.16、PyArrow 26.0.1、DuckDB 1.5.0，真实本地 Parquet 写读。旧文件含前日最后一秒和当日 23:45；新文件含换日边界前一秒和恰在北京时间 00:00 的时刻。

| 路径 | 12 月 21 日 | 12 月 22 日 | 12 月 23 日 |
| --- | ---: | ---: | ---: |
| UTC 会话直接按列名合并后归日 | 1 笔 / 300 分 | 2 笔 / 700 分 | 1 笔 / 1,200 分 |
| 先按来源统一时刻再显式归日 | 2 笔 / 500 分 | 2 笔 / 1,700 分 | 无成交行 |

两者总额都为 2,200 分。显式版本在 DuckDB 会话改为洛杉矶时结果不变；错配类型和未知来源标签被拒。只验固定两种格式、本地不可变合成文件，未验证真实渠道、涉及夏令时的无时区旧格式、对象存储或大文件扫描。
