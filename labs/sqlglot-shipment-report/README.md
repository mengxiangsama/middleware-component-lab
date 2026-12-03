# SQLGlot 把 SQLite 发货日报迁移到 DuckDB

发货日报原先在 SQLite 运行，需要迁移到 DuckDB 进行本地分析。源查询用 SQLite 的方括号列别名和 `STRFTIME` 参数顺序。SQLGlot 根据源与目标方言重写查询，项目用同一份发货数据在两端分别执行，逐行核对迁移结果。

| 组件 | 在项目中的用法 |
| --- | --- |
| SQLite | 执行保留在版本库中的原日报 SQL，给迁移回归提供参考值。 |
| SQLGlot | 以 `sqlite` 解析语法并生成 `duckdb` SQL，将已标记的不支持转换作为错误抛出。 |
| DuckDB | 执行生成后的查询，复核日期边界、发货单数、货运金额及输出列名。 |

## 接入步骤

1. 将要迁移的查询保存为 [源 SQL](shipment_report.sqlite.sql)，并写一组可在两个引擎运行的按日样例。原表时间列在 SQLite 中以 ISO 文本保存，在 DuckDB 中用 `TIMESTAMP`。
2. 使用 `sqlglot.transpile(query, read="sqlite", write="duckdb", unsupported_level=ErrorLevel.RAISE)` 转换。本例将时间参数放到 DuckDB `STRFTIME` 的第一个位置，将 `[report day]` 写成双引号标识符，同时显式写出排序的 NULL 位置。
3. 在 [回归测试](test_translated_report.py) 内分别执行两个版本。先核对源结果与业务预期，再逐行对照目标结果，并保留相同的列名。正式迁移时可针对所用查询加入时间、NULL、精度和排序的样本。

## 运行与验证

实测 Python 3.13、SQLGlot 30.37.0 和 DuckDB 2.0.1。两个数据库都用进程内模式。

```sh
cd labs/sqlglot-shipment-report
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -B -m unittest -v test_translated_report
```

| 报表日 | 仓库 | 发货单数 | 运费总额（分） |
| --- | --- | ---: | ---: |
| 2026-12-01 | EAST | 1 | 775 |
| 2026-12-02 | EAST | 2 | 420 |
| 2026-12-02 | WEST | 1 | 900 |

实测原查询在 SQLite 通过，直接交给 DuckDB 时方括号别名导致解析错误，转换后的查询得到完全相同的三行。一条缺少数据表名的 SQL 在转换阶段触发 `ParseError`。

## 官方资料

- [SQLGlot 转换示例与不支持语法处理](https://github.com/tobymao/sqlglot#examples)
- [SQLite 日期函数](https://www.sqlite.org/lang_datefunc.html)
- [DuckDB 日期格式函数](https://duckdb.org/docs/stable/sql/functions/dateformat.html)
