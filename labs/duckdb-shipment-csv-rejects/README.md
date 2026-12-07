# DuckDB：CSV 能读完，不代表发货批次可以确认

**解决什么问题：** 承运商提交四条发货记录，其中一条件数写成文本 x，另一条是合法整数却为负。DuckDB 开启允许扫描异常行后能返回部分数据，但以“查询成功”为准入条件，会把缺件或错误件数发出去。

**怎么使用：** 用明确 schema 的 `read_csv(..., store_rejects=true)` 写入临时表，同时核对该次扫描的 `reject_errors`。按扫描、文件、行号去重统计有问题的行，不直接把错误条目数当行数。解析结果还需要业务校验（文本运单 ID、正件数、唯一键）与可信清单校验（预期行数、件数）。只有全部通过才替换上次结果；失败时保留旧报表，不截断异常统计当通过。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/duckdb-shipment-csv-rejects/requirements.txt
.venv/bin/python -B labs/duckdb-shipment-csv-rejects/verify.py
```

Linux / CPython 3.12.16 / DuckDB 1.5.0 实测。严格读拒绝 x；容错读保留 3 条，其中 1 条负件数仍需业务拒绝，保留旧批 1 条 1 件。更正后发布 4 条 11 件；缺最后一行但语法没问题时，扫描日志零错误，清单仍拒绝 3 条 9 件。两个文本编号 `000042` 与 `42` 都保留。这里只测独立内存数据库和合成临时 CSV，“发布”仅代表选中新报表内容，不验证生产落库或并发提交。

[DuckDB 异常 CSV 与拒绝表](https://duckdb.org/docs/1.4/data/csv/reading_faulty_csv_files) · [CSV 导入参数](https://duckdb.org/docs/stable/data/csv/overview) · [上游 CSV 测试目录](https://github.com/duckdb/duckdb/tree/main/test/sql/copy/csv)
