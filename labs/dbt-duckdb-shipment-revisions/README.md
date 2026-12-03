# dbt Core + DuckDB 按修订号增量更新发货费用

## 在项目中解决什么问题

运费对账的上游可能晚到、重发或更正同一运单的金额。报表需要保留每张运单最近一次确认的费用，旧版本重发时也不能把新费用覆盖掉。用 dbt 管理 SQL 模型及数据测试，由 DuckDB 执行增量合并。

## 怎么一起用

1. 用 [dbt profile](profiles.yml) 把 dbt 连到 DuckDB 文件。声明 [source](models/warehouse.yml) 指向原始批次，每条记录包含运单号、按运单递增的修订号和以分计的费用。同一批次内的运单号与修订号组合唯一。
2. 在 [费用模型](models/shipment_fees.sql) 里先用窗口函数取同一批次每张运单的最高修订。把 `shipment_id` 设为 `unique_key`，由增量 `merge` 匹配现有行。已有运单只有在修订号更高时才送入合并，新运单会直接新增。
3. 用 `dbt build` 同时执行增量模型与运单号的非空、唯一性检查。第一次建表需要完整的起始批次。可以从完整的版本历史重建报表；生产中仅保留当前增量批次时，重建前应先准备完整数据源。

## 运行与验证

在 Python 3.13 虚拟环境中，从仓库根目录执行。

```bash
python -m pip install -r labs/dbt-duckdb-shipment-revisions/requirements.txt
python -B labs/dbt-duckdb-shipment-revisions/verify.py
```

[验证程序](verify.py)在临时目录生成 DuckDB 文件与测试项目，每批调用实际的 `dbt build`，再用 DuckDB 读取所有结果行。退出时清理数据库、编译和日志文件。

Python 3.13.7、dbt Core 1.12.8、dbt-duckdb 1.11.1 与 DuckDB 2.0.1 实测。

| 批次 | 实测结果 |
| --- | --- |
| 首次写入 S101 和 S102 | 2 张运单，合计 3300 分 |
| S101 的两次更正与新运单 S103 | 只保留 S101 修订 3 的 1500 分。3 张运单合计 4250 分 |
| 迟到的 S101 修订 2、重发 S103、新运单 S104 | S101 保持 1500 分，S104 新增。4 张运单合计 4350 分 |
| 再次提交同一批 | 4 张运单及 4350 分均保持一致 |

四次构建都通过一个模型和两项数据测试。 对照移除修订号判断，迟到的 S101 修订 2 将该运单从 1500 分改回 1300 分，验证程序在第三次构建后检测到错误。

[dbt 增量模型](https://docs.getdbt.com/docs/build/incremental-models) · [DuckDB 适配器](https://github.com/duckdb/dbt-duckdb/releases/tag/1.11.1) · [DuckDB MERGE INTO](https://duckdb.org/docs/stable/sql/statements/merge_into.html)
