# DuckDB + Parquet 合并改版前后的订单导出

## 在项目中解决什么问题

财务按渠道核对订单时，要同时读取旧版和新版导出。新版 Parquet 交换了字段顺序，并新增 `discount_cents`。DuckDB 用 `read_parquet(..., union_by_name = true)` 按列名合并文件，旧文件缺失的优惠金额以 `NULL` 出现在查询中。这样可以保留订单总金额，并单独统计已知优惠的覆盖范围。[DuckDB 合并文件结构](https://duckdb.org/docs/lts/data/multiple_files/combining_schemas)

## 怎么使用

1. 确认各批次共同字段的含义和类型。示例用整数分保存订单总额与优惠，用订单号和渠道标识每条记录。
2. 把当期需要核对的文件列表传给 `read_parquet`，启用 `union_by_name`，再显式选择业务列。保留 `NULL`，同时输出订单总数和优惠已知的订单数。
3. 用 `COUNT(discount_cents)` 统计已知优惠的订单。声明优惠为 0 的订单会计入这个数。用 `SUM(discount_cents)` 汇总已知优惠，整组没有已知值时会返回 `NULL`。[Parquet 读写](https://duckdb.org/docs/stable/data/parquet/overview) · [DuckDB 聚合函数](https://duckdb.org/docs/stable/sql/functions/aggregates)

[报表 SQL](report.sql) 的参数是 Python 文件路径列表。`union_by_name` 适用于此处的同名兼容字段和增列。如果字段改名或含义改变，先为不同文件版本建立显式映射，再汇总。

## 怎么运行和验证

在仓库根目录运行，准备 Python 3.12 或更新版本。

```sh
(
  lab_venv=$(mktemp -d)
  trap 'rm -rf -- "$lab_venv"' EXIT
  python3 -m venv "$lab_venv"
  "$lab_venv/bin/python" -m pip install -r labs/duckdb-parquet-schema/requirements.txt
  "$lab_venv/bin/python" -B labs/duckdb-parquet-schema/verify.py
)
```

脚本在临时目录写出两份真实 Parquet。默认按旧文件在前读取时，结果结构中没有新增的优惠列。启用按名称合并后，按两个文件顺序分别读取，逐行核对订单号、渠道、金额和优惠。旧记录与新版未填写记录的优惠都保持 `NULL`，新版明确填写的 0 保持为 0。

| 渠道 | 订单数 | 总金额（分） | 优惠已知订单数 | 已知优惠合计（分） |
| --- | ---: | ---: | ---: | ---: |
| app | 3 | 4,700 | 2 | 200 |
| web | 2 | 4,300 | 0 | `NULL` |

2026-12-03 在 macOS 26.5 ARM64、Python 3.13.7 和 DuckDB 2.0.1 上实测通过。

[DuckDB 2.0.1](https://github.com/duckdb/duckdb/releases/tag/v2.0.1) · [实验脚本](verify.py)
