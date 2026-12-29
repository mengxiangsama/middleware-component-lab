# PyArrow CSV + DuckDB：先锁定运单和金额类型，再发布对账 Parquet

## 解决什么问题，怎么使用

供应商对账 CSV 的运单号是文本 `000123`，金额 `19.90` 要按分核对。自动推断可能把运单变成整数 123，金额变成浮点。用 PyArrow 在读入时显式指定列类型，任何必填或小数位错误都在写文件前拒绝；DuckDB 再读取实际 Parquet 核对总额。

准备 Python 3.12 或 3.13、pip 和可下载 wheel 的网络。从仓库根目录运行：

```sh
sh labs/arrow-csv-settlement-parquet/verify.sh
```

脚本隔离安装 PyArrow 26.0.1 和 DuckDB 1.4.4，用合成 CSV 写真实临时 Parquet，退出后清理。

## 在哪里接入

1. 读取输入前定下合同：`shipment_id` 是不可丢前导零的字符串；`amount` 为 `decimal128(12, 2)`，负数是允许的冲减。用 `csv.ConvertOptions(column_types=...)` 固定。必要时另加强 ID 格式、唯一和金额范围校验；解析层检查列名与必填，发布前还需[独立批次行数](#expected-rows)。
2. 在尝试写 Parquet 之前处理整批转换错误，拒绝多余小数位且无法无损转换的值。空金额和空 ID 也拒绝；不默认补 0，不取两位小数把异常吞掉。通过校验后按[单文件发布流程](#settlement-replace)处理写入失败。
3. Parquet 保存 Decimal 与文本类型；DuckDB 使用 `read_parquet` 校验各条原始 ID 和金额，并用 `sum(amount)` 从真实落盘结果核对。并非只对内存数据做比较。

## 如何核对

| 输入组合 | 实际结果 |
| --- | --- |
| 默认推断合成 CSV | 运单类型 int64、首行成了 123；金额为 float64 |
| 显式字符串和 Decimal | 首行 000123 原样，19.90 − 5.00 + 0.10 + 0.20 = 15.20 |
| 19.999、空金额、空运单 | 均在写入前拒绝，之前 Parquet 字节不变 |

不测试生产供应商表、跨文件事务、真实磁盘损坏或对象存储；示例也没有运行任何在线支付操作。

[PyArrow CSV ConvertOptions](https://arrow.apache.org/docs/python/generated/pyarrow.csv.ConvertOptions.html) · [Arrow decimal128](https://arrow.apache.org/docs/python/generated/pyarrow.decimal128.html) · [Apache Arrow 源码](https://github.com/apache/arrow) · [DuckDB Parquet](https://duckdb.org/docs/stable/data/parquet/overview)

<a id="settlement-replace"></a>
## 写到一半报错，上版日账还能查吗？

直接写正式路径有风险。2026-12-25 在 macOS 26.5 arm64、Python 3.13.7、PyArrow 26.0.1、DuckDB 1.4.4 上复测旧实现，仅把子进程的单文件大小上限设成 128 字节。写入报 EFBIG 后原先 799 字节的文件已不存在。[上游实现](https://raw.githubusercontent.com/apache/arrow/apache-arrow-26.0.1/python/pyarrow/parquet/core.py)在写入异常时会尝试删除目标。

建议在[运单对账导出](../../docs/scenarios/shipment-export-filter.md#settlement-replace)中让 [replace_with_validated](verify.py) 先核对同批次的 expected_rows，再写可信目录内的临时路径，校验类型和明细后再同目录替换。读取方只打开正式文件名，不能扫描目录下全部 Parquet。重跑同一批按整版替换，不累加。使用同一账户读写，替换文件不会继承旧文件的权限。

在 macOS 或 Linux 从仓库根运行上面的[验证脚本](verify.sh)，核对退出码 0 和最后三行。

```text
EFBIG: previous bytes intact, total=15.20
swapped amounts: rejected, previous total=15.20
retry and replay: total=16.20, no staging files
```

- 写入超限来自系统实际拒写。两票金额互换由测试替换写入函数注入，仍用真实 Parquet 和 DuckDB 回读。两种失败后都检查旧文件字节、合计 15.20 和目录无残件。输入本身有误时这项比较无法发现。
- 排除写入限制后把 000123 从 19.90 改到 20.90，两次发布合计均为 16.20。首次发布失败时没有旧版可用，应报缺报。
- 仅限小批量单写者，需预留新旧两份空间。多个任务同时发布可能被迟到旧版覆盖。强杀可能留下临时文件，确认无活跃写者和文件归属再回收。未验证断电持久性、真实磁盘耗尽或并发读取。

[写入接口](https://arrow.apache.org/docs/python/generated/pyarrow.parquet.write_table.html) · [上游测试](https://raw.githubusercontent.com/apache/arrow/apache-arrow-26.0.1/python/pyarrow/tests/parquet/test_basic.py) · [DuckDB 1.4 读取示例](https://duckdb.org/docs/1.4/data/parquet/overview.html) · [同文件系统替换](https://docs.python.org/3/library/os.html#os.replace)

<a id="expected-rows"></a>
## 供应商只传了表头，是零单还是漏传？

先暂停发布。只有独立封账记录确认同一供应商、账期和版本确为零行，才发布有完整列定义的空表。原来的逐票比对能发现文件写错，却无法发现传来的 CSV 本身只有表头。

在单写者导入任务取得已核准的源文件和独立控制数后，调用 [replace_with_validated](verify.py)。调用方现在必须传关键字参数 expected_rows。这里数的是明细行，包含冲减，不按运单号去重。

```python
replace_with_validated(payload, path, expected_rows=approved_batch.line_count)
```

- PyArrow 转换后、创建临时文件前比较 num_rows。缺控制数、非整数、负数或行数不符时停止换版，告警并重新取得同版文件和清单。不能从待验 CSV 自算预期值，也不要把缺失默认成 0。
- 通过后沿用 DuckDB 落盘核验及同目录替换。零单需要核对 count(*) 为 0，此时 sum(amount) 为 NULL。重复发布同一批不会追加。旧批覆盖新批需另加版本控制。
- 两份数据行数一致仍可能错票。若源文件未经逐票核准，先用[独立日账清单](../../docs/scenarios/shipment-export-filter.md#daily-statement)核对身份与金额。本例不验证清单来源和并发发布。

仓库根按页首依赖运行 `sh labs/arrow-csv-settlement-parquet/verify.sh`。2026-12-30，macOS 26.5 arm64、Python 3.13.7、PyArrow 26.0.1、DuckDB 1.4.4。旧版实测表头覆盖后从 4 行 15.20 变成 0 行。修复后预期 4 行却只到 0 或 3 行时旧文件字节保持一致。确认零行后连续发布两次均保留列类型，随后发布更正批。

```text
header only, short batch and invalid counts held: rows=4 sum=15.20
confirmed zero and replay: rows=0 sum=NULL; next batch: rows=4 sum=16.20
```

[Arrow 表行数](https://arrow.apache.org/docs/python/generated/pyarrow.Table.html#pyarrow.Table.num_rows) · [CSV 测试](https://github.com/apache/arrow/blob/apache-arrow-26.0.1/python/pyarrow/tests/test_csv.py)
