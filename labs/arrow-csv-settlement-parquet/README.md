# PyArrow CSV + DuckDB：先锁定运单和金额类型，再发布对账 Parquet

## 解决什么问题，怎么使用

供应商对账 CSV 的运单号是文本 `000123`，金额 `19.90` 要按分核对。自动推断可能把运单变成整数 123，金额变成浮点。用 PyArrow 在读入时显式指定列类型，任何必填或小数位错误都在写文件前拒绝；DuckDB 再读取实际 Parquet 核对总额。

准备 Python 3.12、pip 和可下载 wheel 的网络。从仓库根目录运行：

```sh
sh labs/arrow-csv-settlement-parquet/verify.sh
```

脚本隔离安装 PyArrow 26.0.1 和 DuckDB 1.4.4，用合成 CSV 写真实临时 Parquet，退出后清理。

## 在哪里接入

1. 读取输入前定下合同：`shipment_id` 是不可丢前导零的字符串；`amount` 为 `decimal128(12, 2)`，负数是允许的冲减。用 `csv.ConvertOptions(column_types=...)` 固定。必要时另加强 ID 格式、唯一和金额范围校验；示例只检查列名与必填。
2. 在尝试写 Parquet 之前处理整批转换错误，拒绝多余小数位且无法无损转换的值。空金额和空 ID 也拒绝；不默认补 0，不取两位小数把异常吞掉。样例保留已有文件只覆盖验证阶段，真实写盘失败还要使用临时文件和独立发布机制。
3. Parquet 保存 Decimal 与文本类型；DuckDB 使用 `read_parquet` 校验各条原始 ID 和金额，并用 `sum(amount)` 从真实落盘结果核对。并非只对内存数据做比较。

## 如何核对

| 输入组合 | 实际结果 |
| --- | --- |
| 默认推断合成 CSV | 运单类型 int64、首行成了 123；金额为 float64 |
| 显式字符串和 Decimal | 首行 000123 原样，19.90 − 5.00 + 0.10 + 0.20 = 15.20 |
| 19.999、空金额、空运单 | 均在写入前拒绝，之前 Parquet 字节不变 |

不测试生产供应商表、跨文件事务、磁盘故障或对象存储；示例也没有运行任何在线支付操作。

[PyArrow CSV ConvertOptions](https://arrow.apache.org/docs/python/generated/pyarrow.csv.ConvertOptions.html) · [Arrow decimal128](https://arrow.apache.org/docs/python/generated/pyarrow.decimal128.html) · [Apache Arrow 源码](https://github.com/apache/arrow) · [DuckDB Parquet](https://duckdb.org/docs/stable/data/parquet/overview)
