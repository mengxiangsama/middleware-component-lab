# PyArrow：仓库编码分区要显式用字符串

**解决什么问题**：运费 Parquet 按仓库放进 `warehouse=000042/` 和 `warehouse=42/`。自动推断若把它们都当成数字 42，就会合并两个仓库的费用。旧目录没有仓库值时，也不能默认归到任何仓库。

**怎么使用**：读 Hive 风格目录时，用 `ds.partitioning` 指定 `warehouse` 是字符串，再按原始编码筛选。示例需要 Python 3、pip 和可用的 PyArrow 26.0.1 wheel。脚本只写临时 Parquet 并使用隔离依赖目录：

```bash
sh labs/arrow-hive-warehouse-key/verify.sh
```

## 接入报表作业

```python
import pyarrow as pa
import pyarrow.dataset as ds

layout = ds.partitioning(pa.schema([("warehouse", pa.string())]), flavor="hive")
shipments = ds.dataset("shipments", format="parquet", partitioning=layout)
selected = shipments.to_table(filter=ds.field("warehouse") == "000042")
missing_warehouse = shipments.to_table(filter=ds.field("warehouse").is_null())
```

分区字段来自目录段，不必重复写进每个 Parquet 文件。表内或上游返回的仓库编码也要保留字符串类型；若不同系统业务上确实把两种写法视为同一仓，要使用显式映射，而不是让类型推断替业务做决定。遇到缺分区键的历史文件，单独对账或补映射，避免静默漏掉。

## 核对结果

脚本实际写入三个 Parquet 文件。自动推断会将编码列解析为 `int32`，筛选数字 42 会读到两个目录的运费共 3790 分。显式字符串后筛 `000042` 只返回对应运单，金额 1190 分；筛 `42` 读到另一单，金额 2600 分。没有仓库的历史记录保留为 NULL，单独核对 500 分。分区表达式能提前排除已知 `42` 目录，但无分区键的旧文件仍出现在 `get_fragments(filter=...)` 的候选列表，不能把候选当成最终匹配；扫描后的结果剔除 NULL。测试仅使用本地合成文件与实际 PyArrow Dataset，不代表 S3 列举、访问权限或生产性能。

[PyArrow HivePartitioning](https://arrow.apache.org/docs/python/generated/pyarrow.dataset.HivePartitioning.html) · [分区类型配置](https://arrow.apache.org/docs/python/generated/pyarrow.dataset.partitioning.html)
