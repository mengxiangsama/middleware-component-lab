# PyArrow + DuckDB：合并新旧 Parquet 前，先统一支付时间语义

**解决什么问题？** 旧支付导出的字段是北京时间墙钟，不带时区；新导出保存 UTC 时刻。两列都叫 `paid_at`，按名字合并可以成功，但会把部分实收错放到隔日。示例全期仍是 2,200 分，12 月 22 日却从 1,700 分错成 700 分。

**怎么使用？** 导出端用 PyArrow 把旧文件的 `timestamp("us")` 和新文件的 `timestamp("us", tz="UTC")` 明确区分。对账端在聚合前[检查必填值](#payment-null)，核对文件来源契约和类型。DuckDB 先分别解释时间，再合并，同一个时刻显式转为北京时间后取日期。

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

<a id="payment-null"></a>

## 为什么少了一笔金额，日报却仍显示两笔付款？

**建议按整批拒绝缺值。** 一笔 700 分和一笔金额未知的实收，不能发布成两笔合计 700 分。按[支付日报场景](../../docs/scenarios/daily-sales-day-boundary.md#payment-null)在作业入口调用 [fixed](check.py)，传 DuckDB 连接和两个独立的本地文件路径。限定同币种、单笔一行、无重叠，使用封存文件，路径不含通配符。

1. `approved` 要求唯一的 `cents` 列为 Int64 整数分，唯一的 `paid_at` 列符合该来源时间类型。PyArrow 只选这两列逐批检查，任一空值都停止。显式零分仍参与计数，是否允许零元交易由上游规则决定。
2. 两份都通过后，DuckDB 再读文件并归日。预检增加读取开销，无法防止校验后被并发换档。遇到异常保留旧报表并标明时段，隔离问题文件，要求源端按原批次补发完整快照。重算后核对笔数和分再替换，不能追加。
3. 依赖见 [requirements.txt](requirements.txt)。在仓库根执行 `sh labs/arrow-duckdb-payment-day/verify.sh`，核对 [缺值与重发测试](verify_contract.py) 末两行。

```text
missing cents/time and wrong types blocked; row 65537 blocked
reissued: 2 payments / 1700 cents in both zones; explicit zero preserved
```

2026-12-26，macOS 26.5 arm64、Python 3.13.7、PyArrow 26.0.1、DuckDB 1.5.0。旧查询实测 12 月 22 日两笔 700 分。修复后空金额、空时间、字符串和浮点金额均被拦截，第 65537 行空金额也未漏过。补齐 1000 分后 UTC 和洛杉矶会话均得到两笔 1700 分。另验显式零分加 1000 分仍为两笔。未验证交易真实性、漏行、并发发布或对象存储。

[DuckDB 聚合与空值](https://duckdb.org/docs/1.5/sql/functions/aggregates.html) · [Arrow 分批读取示例](https://arrow.apache.org/docs/python/generated/pyarrow.parquet.ParquetFile.html) · [26.0.1 实现](https://raw.githubusercontent.com/apache/arrow/apache-arrow-26.0.1/python/pyarrow/parquet/core.py)
