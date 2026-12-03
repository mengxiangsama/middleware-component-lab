# Polars：对账关联时检查仓库档案的多对一关系

发货对账表需要给每笔运费补上商家对应的仓库名称。同一个商家和仓库在档案里出现两次时，一笔运费可能在关联后变为两行。Polars 可以在执行关联时验证档案键的唯一性，让对账任务在生成汇总前发现这类数据问题。

## 接入对账任务

1. 将运费明细和仓库档案读成 Polars `LazyFrame`。金额使用整数分，商家 ID 和仓库 ID 一起作为匹配键。同名仓库编码可以在不同商家下使用。
2. 调用 [`attach_warehouse_profiles`](reconciliation.py) 做左关联，用 `validate="m:1"` 校验右侧档案对联合键的唯一性。这样多笔费用可以对应同一个仓库档案。
3. 调用 `collect()`，让 Polars 执行关联和校验。校验通过后再汇总或导出报表。用 `profile_found` 识别待补档案的记录，它们的运费仍保留在明细和总额中。

## 本地验证

实测使用 Python 3.13.7、Polars 2.2.0。示例在内存构造四笔运费和仓库档案，用实际查询结果核对行数、仓库名称和分币总额。

```bash
cd labs/polars-shipment-join-cardinality
python3 -m venv .venv
.venv/bin/python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt
.venv/bin/python -B -m unittest -v
```

| 检查 | 实测结果 |
| --- | --- |
| 两个商家共享仓库编码 `east` | 按联合键分别关联到 A 东仓、B 东仓，四笔运费合计 4,509 分 |
| `shipment-104` 的档案缺失 | 保留这笔 700 分运费，`profile_found=false` |
| 给同一个商家的 `east` 添加重复档案 | 默认关联会产生 6 行、总额变为 7,808 分。使用 `m:1` 的查询在 `collect()` 时报告校验失败 |

## 官方参考

- [Polars LazyFrame.join 与关联基数](https://docs.pola.rs/api/python/stable/reference/lazyframe/api/polars.LazyFrame.join.html)
- [Polars Lazy API](https://docs.pola.rs/user-guide/lazy/using/)
- [Polars 2.2.0 发布说明](https://github.com/pola-rs/polars/releases/tag/py-2.2.0)
