# Delta Lake 与 PyArrow 合并发货状态和费用

仓库每天导出发货状态和费用，报表需要每张发货单的最新记录。导出批次可能重跑，也可能晚到。用 PyArrow 准备一批待导入的数据，再通过 delta-rs 对 Delta Lake 表执行 `MERGE`，可以在一次事务里更新已有发货单并插入新发货单。

## 接入项目

1. 为目标表和批次指定相同的 Arrow 字段类型。用稳定且唯一的 `shipment_id` 匹配发货单，用整数分保存 `fee_cents`。每个批次对同一张发货单只保留源版本号最大的那条完整记录。
2. 由仓库系统为每张发货单提供递增的 `source_revision`。已有发货单仅在源版本号大于表内版本号时更新状态、费用和版本号。首次出现的发货单直接插入。
3. 执行 [shipment_merge.py](shipment_merge.py) 中的 `merge_shipments(table_path, batch)`，读取更新和插入数量。报表重新打开 Delta 表取得当前版本，再读取费用数据。需要核对提交时，通过 `DeltaTable.history()` 查看操作记录。

## 验证

实测使用 Python 3.13.7、deltalake 1.7.0 和 PyArrow 26.0.1。测试会在临时目录创建 Delta 表并自动清理，读取的是实际写入的 Parquet 数据和 Delta 事务日志。

```bash
cd labs/delta-rs-shipment-merge
python3 -m venv .venv
.venv/bin/python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt
.venv/bin/python -B -m unittest -v
```

| 批次 | 更新 | 插入 | 执行后表版本 |
| --- | ---: | ---: | ---: |
| 首次导入 | 1 | 1 | 1 |
| 原批次重放 | 0 | 0 | 1 |
| 晚到的旧版本 | 0 | 0 | 1 |

首次导入后，`shipment-101` 的已发货费用为 1,599 分，`shipment-102` 保持 700 分，新入表的 `shipment-103` 为 2,500 分，三笔合计 4,799 分。原批次重放和旧版本晚到后，数据和合计保持不变。在这一组数据和版本下，事务日志只记录初始 `WRITE` 和首次 `MERGE`，后续两次操作均未产生新提交。

## 官方参考

- [delta-rs 的 MERGE、Upsert 和 Conditional Updates](https://delta-io.github.io/delta-rs/latest/usage/merging-tables/)
- [DeltaTable API 与历史记录](https://delta-io.github.io/delta-rs/latest/api/delta_table/)
- [PyArrow Table](https://arrow.apache.org/docs/python/generated/pyarrow.Table.html)
