# PyArrow + DuckDB：合并新旧 Parquet 前，先统一支付时间语义

**解决什么问题？** 旧支付导出的字段是北京时间墙钟，不带时区；新导出保存 UTC 时刻。两列都叫 `paid_at`，按名字合并可以成功，但会把部分实收错放到隔日。示例全期仍是 2,200 分，12 月 22 日却从 1,700 分错成 700 分。

**怎么使用？** 导出端用 PyArrow 把旧文件的 `timestamp("us")` 和新文件的 `timestamp("us", tz="UTC")` 明确区分。对账端在聚合前[检查必填值](#payment-null)，核对文件来源契约和类型。DuckDB 先分别解释时间，再合并，同一个时刻显式转为北京时间后取日期。

1. 来源批准清单为每组文件声明格式。旧源声明「按北京时间写出的墙钟」才可用上海时区解释；单靠无时区类型无法辨认它到底是北京、UTC 还是当地时间。未知格式、同名异义或类型不符时拒绝出新版，回到导出者核对。校验与读取应针对同一份不可变文件，示例不模拟原地换文件。
2. 拆成两路。先绑定已核验的文件，再在同一个 DuckDB 本地作业执行 [示例聚合](check.py)。只对旧文件调用 `timezone('Asia/Shanghai', paid_at)`，把北京时间墙钟解释成时刻；新文件已是时刻，不再解释一次。两路统一后才合并。示例四笔是互斥付款，若两路本应互斥却出现重叠，用[独立清单核对](#payment-manifest)后再决定是否重导。
3. 后续按 `CAST(timezone('Asia/Shanghai', instant) AS DATE)` 归日，同时核对笔数和金额，不能仅比较全期金额。长期更简单的方案是统一产出有明确时刻语义的数据契约，并保留适配旧文件的只读过程。

```sql
SELECT timezone('Asia/Shanghai', paid_at) AS instant, cents
FROM read_parquet(?, hive_partitioning=false)
UNION ALL
SELECT paid_at AS instant, cents
FROM read_parquet(?, hive_partitioning=false)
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
3. 依赖见 [requirements.txt](requirements.txt)。在仓库根执行 `sh labs/arrow-duckdb-payment-day/verify.sh`，核对 [缺值与重发测试](verify_contract.py) 的输出。

```text
missing cents/time and wrong types blocked; row 65537 blocked
reissued: 2 payments / 1700 cents in both zones; explicit zero preserved
```

2026-12-26，macOS 26.5 arm64、Python 3.13.7、PyArrow 26.0.1、DuckDB 1.5.0。旧查询实测 12 月 22 日两笔 700 分。修复后空金额、空时间、字符串和浮点金额均被拦截，第 65537 行空金额也未漏过。补齐 1000 分后 UTC 和洛杉矶会话均得到两笔 1700 分。另验显式零分加 1000 分仍为两笔。未验证交易真实性、漏行、并发发布或对象存储。

[DuckDB 聚合与空值](https://duckdb.org/docs/1.5/sql/functions/aggregates.html) · [Arrow 分批读取示例](https://arrow.apache.org/docs/python/generated/pyarrow.parquet.ParquetFile.html) · [26.0.1 实现](https://raw.githubusercontent.com/apache/arrow/apache-arrow-26.0.1/python/pyarrow/parquet/core.py)

<a id="payment-manifest"></a>

## 两笔合计 1000 分，如何发现两行其实是同一笔？

**建议在合并后、按日汇总前核对独立账本。** 适用于一个商户、一个币种、同一封账范围且每个支付号只应出现一次的非空批次。仅需处理时区且来源已经逐笔核准时，沿用 `fixed` 可省去临时表和两次差集计算。[方案选择](../../docs/scenarios/daily-sales-day-boundary.md#payment-manifest)

1. 在 [check.py](check.py) 调用 `reconciled(local, utc, manifest)`。前两份沿用页首格式，第三份由独立来源提供 UTC 时刻、Int64 分和字符串 `ref`。三份都要封存，使用明确的单文件路径。付款号区分大小写和前导零，只允许 ASCII 字母、数字、下划线及连字符。清单不得从被核对文件反推。
2. PyArrow 预检三份文件。[禁用目录分区推断](#physical-columns)后，DuckDB 在独立连接内保留合并明细和清单，拒绝空清单与重复或不合规的清单编号。双向 `EXCEPT ALL` 按三列比较，保留重复次数。缺一多一也可能是同号改了时间或金额，需查原始记录。只有两侧差异都为空才从已核对的临时表汇总。
3. 失败保留上次已发布结果，查明差异并重新获取同一批次，整批重算后替换。不能直接按号去重掩盖漏单。示例只返回结果，不执行换表。零交易日需要独立封账证明，不能靠空文件确认。

使用页首依赖，在仓库根运行 `sh labs/arrow-duckdb-payment-day/verify.sh`，核对[逐笔核对输出](verify_manifest.py)。

```text
same 2/1000: missing=1 extra=1; extra replay, time and amount drift blocked
reissued 01 and 1: 2026-12-22 2/1000 twice; invalid ledgers blocked
```

2026-12-26，macOS 26.5 arm64、Python 3.13.7、PyArrow 26.0.1、DuckDB 1.5.0。两轮及独立脚本均通过。实际写读临时 Parquet，等额漏重、额外重放、偏一秒、差一分均被拒。更正后两次重算一致。清单为独立测试输入，未验证上游可信性、幂等发布或读取期间换档。

[DuckDB 1.5 差集示例](https://duckdb.org/docs/1.5/sql/query_syntax/setops.html) · [集合运算实现](https://raw.githubusercontent.com/duckdb/duckdb/v1.5.0/src/execution/physical_plan/plan_set_operation.cpp)

<a id="physical-columns"></a>
## 为什么放进 cents=900 目录后，明细和清单一起变了？

已封存文件内的付款号、付款时间和分是本例的依据。即使传入明确的文件路径，DuckDB 也可能从上级目录推断 Hive 分区。同名时，两边可能同时读到目录值。PyArrow 用 ParquetFile 预检文件内列，无法替后续 SQL 决定从哪里读取。

[支付日报入口](../../docs/scenarios/daily-sales-day-boundary.md#payment-directory)的 [payment_rows 与 reconciled](check.py) 在旧源、新源和清单三处都显式使用 `read_parquet(?, hive_partitioning=false)`，只对当前读取生效。仍需独立清单，单独调用 fixed 只验证列并汇总。若业务字段只存于目录，先另行定义分区类型、来源和冲突规则，不可直接套用本方案。

从仓库根执行 `sh labs/arrow-duckdb-payment-day/verify.sh`。看[目录对照测试](verify_partitions.py)末四行。

~~~text
auto: files=1800 ledger=1800; physical totals 300 vs 350
cents=900 mismatch blocked; reissued 2026-12-22 2/300 twice
ref=OTHER mismatch blocked; reissued 2026-12-22 2/300 twice
paid_at=2026-12-25 mismatch blocked; reissued 2026-12-22 2/300 twice
~~~

2026-12-28，macOS 26.5 arm64、CPython 3.13.7、PyArrow 26.0.1、DuckDB 1.5.0。旧版实测两笔文件内合计 300 分，清单合计 350 分，旧对账却通过并报 1800 分。新入口在三类目录下都拒绝第二笔 200 与 250 分的差异。确认来源并补发正确清单后，同一封存输入两次重算均得 12 月 22 日两笔 300 分。只验证本机合成 Parquet，不覆盖并发换档或真实渠道。

若曾从同名分区目录读数，先暂停发布并保留旧版。按原批次逐笔复核独立来源，不能为过校验修改清单。差异查清后重算受影响日期，再按发布流程替换。

参考 [DuckDB 分区示例](https://duckdb.org/docs/1.5/data/partitioning/hive_partitioning.html) · [1.5.0 多文件读取实现](https://raw.githubusercontent.com/duckdb/duckdb/v1.5.0/src/common/multi_file/multi_file_reader.cpp) · [PyArrow ParquetFile](https://arrow.apache.org/docs/python/generated/pyarrow.parquet.ParquetFile.html)
