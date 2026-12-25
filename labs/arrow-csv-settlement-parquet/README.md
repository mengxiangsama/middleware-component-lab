# PyArrow CSV + DuckDB：先锁定运单和金额类型，再发布对账 Parquet

## 解决什么问题，怎么使用

供应商对账 CSV 的运单号是文本 `000123`，金额 `19.90` 要按分核对。自动推断可能把运单变成整数 123，金额变成浮点。用 PyArrow 在读入时显式指定列类型，任何必填或小数位错误都在写文件前拒绝；DuckDB 再读取实际 Parquet 核对总额。

准备 Python 3.12 或 3.13、pip 和可下载 wheel 的网络。从仓库根目录运行：

```sh
sh labs/arrow-csv-settlement-parquet/verify.sh
```

脚本隔离安装 PyArrow 26.0.1 和 DuckDB 1.4.4，用合成 CSV 写真实临时 Parquet，退出后清理。

## 在哪里接入

1. 读取输入前定下合同：`shipment_id` 是不可丢前导零的字符串；`amount` 为 `decimal128(12, 2)`，负数是允许的冲减。用 `csv.ConvertOptions(column_types=...)` 固定。必要时另加强 ID 格式、唯一和金额范围校验；示例只检查列名与必填。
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

建议在[运单对账导出](../../docs/scenarios/shipment-export-filter.md#settlement-replace)中让 [replace_with_validated](verify.py) 只写可信目录内的临时路径，校验类型和明细后再同目录替换。读取方只打开正式文件名，不能扫描目录下全部 Parquet。重跑同一批按整版替换，不累加。使用同一账户读写，替换文件不会继承旧文件的权限。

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
