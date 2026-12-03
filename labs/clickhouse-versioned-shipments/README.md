# ClickHouse 保留发货流水的最新申报金额

## 在项目中解决什么问题

发货金额会更正，原事件还可能重投或迟到。报表按当前值汇总时，每家门店的同一发货编号应只计一次，并保留最大业务版本。ClickHouse 的 `ReplacingMergeTree` 用排序键识别同一业务记录，用版本列决定保留哪条。查询需要马上得到当前金额时，可用 `FINAL` 按引擎规则合并结果。[ReplacingMergeTree](https://clickhouse.com/docs/reference/engines/table-engines/mergetree-family/replacingmergetree)

## 怎么使用

1. 用门店和发货编号组成稳定的排序键。由业务端为每次更正提供版本号，同一版本重投时保持金额一致。

   ```sql
   CREATE TABLE shipment_value (
       shop_id UInt16,
       shipment_no String,
       event_version UInt64,
       amount_cents UInt64
   ) ENGINE = ReplacingMergeTree(event_version)
   ORDER BY (shop_id, shipment_no);
   ```

2. 每次更正插入一行。实验先写入门店 101 运单第 2 版和它的重投，再写入迟到的第 1 版。门店 202 使用相同运单号，按自己的业务键保留。
3. 查询用于当前报表的记录或金额时，在表上使用 `FINAL`。在合并尚未完成的情况下，核对普通查询与当前状态查询的差异。[查询去重](https://clickhouse.com/docs/concepts/features/operations/update/replacing-merge-tree)

   ```sql
   SELECT shop_id, sum(amount_cents)
   FROM shipment_value FINAL
   GROUP BY shop_id
   ORDER BY shop_id;
   ```

## 怎么运行和验证

准备 Python 3.13 和能安装 [chDB 4.0.2](https://github.com/chdb-io/chdb/releases/tag/v4.0.2) 的环境。在仓库根目录执行。chDB 在 Python 进程内运行真实 ClickHouse 引擎，实验结束后删除临时数据目录。

```sh
env_dir=$(mktemp -d)
trap 'rm -rf -- "$env_dir"' EXIT
python3.13 -m venv "$env_dir"
"$env_dir/bin/python" -m pip install -r labs/clickhouse-versioned-shipments/requirements.txt
"$env_dir/bin/python" labs/clickhouse-versioned-shipments/verify.py
```

| 查法 | 预期结果 |
| --- | --- |
| 暂停后台合并后执行普通查询 | 4 行，合计 4,800 分 |
| 对同一张表使用 `FINAL` | 2 行，合计 2,300 分。门店 101 保留第 2 版 1,500 分，门店 202 保留 800 分 |
| 恢复合并并执行一次实验用 `OPTIMIZE ... FINAL` | 普通查询也变为 2 行、2,300 分 |

2026-12-03 在 macOS 26.5 ARM64、Python 3.13.7 和 chDB 4.0.2 中实测通过，内置 ClickHouse 引擎版本为 25.8.2.1。

## 更正跨分区时的对照

[验证脚本](verify.py)另建一张按 `reported_day` 分区的表，故意把同一运单的第 1 版和第 2 版写进两天。执行实验合并后，普通查询仍有 2 行、2,500 分。用 `FINAL` 并设置 `do_not_merge_across_partitions_select_final = 0`，跨分区只保留第 2 版 1,500 分。将该设置改为 `1` 后，每个分区内独立去重，查询又得到 2 行、2,500 分。

使用分区内的 `FINAL` 优化前，确认同一业务键的所有版本都按稳定字段分到同一个分区，例如采用首次发货日期。生产查询成本需用实际排序键、分区与数据量验证。[ClickHouse 的 `FINAL` 与分区](https://clickhouse.com/resources/engineering/clickhouse-optimize-table-final)
