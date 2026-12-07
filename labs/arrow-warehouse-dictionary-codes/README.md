# Apache Arrow 字典列：合并两批仓库账单时，数字编码不是仓库 ID

**解决什么问题？** 东仓、西仓分别出账，Arrow 用字典列节省仓库名存储。两个分块的编码 0 都合法，却可能分别表示东仓和西仓。报表只核总额看不出错误，两仓金额会被归错。

**怎么使用？** 合并后按逻辑仓库名统计。若下游必须用编码计算，先在本张表内用 `unify_dictionaries()` 统一字典，再用对应字典读回业务键。不要持久化小整数，把它当跨文件或跨日的稳定 ID。

```python
warehouse = table["warehouse"]
warehouse_names = pyarrow.compute.cast(warehouse, pyarrow.string())
# 或：normalized = warehouse.unify_dictionaries()
# 再按 normalized 的字典解释各 chunk 里的索引。
```

## 最小运行

Python 3.12 和 PyArrow 26.0.1。验证程序用 Arrow 真正拼表，不读取外部数据或写数据库：

```sh
sh labs/arrow-warehouse-dictionary-codes/verify.sh
```

| 路径 | 核对结果（分） |
| --- | --- |
| 错把两批的原始编码合并 | 编码 0：1890；编码 1：3100 |
| 按名称解码后聚合 | 东仓 1690；西仓 3300 |
| 统一字典后聚合再映射回名称 | 东仓 1690；西仓 3300 |

三种算法的总额都为 4990 分，只有分仓核对能发现错配。匿名、空仓库值、名称变更或字典基数太大需另定策略；此例仅验证四行内存数据与两个 chunk。[PyArrow 字典统一](https://arrow.apache.org/docs/python/generated/pyarrow.ChunkedArray.html#pyarrow.ChunkedArray.unify_dictionaries) · [Arrow 上游数组测试](https://github.com/apache/arrow/blob/main/python/pyarrow/tests/test_array.py)
