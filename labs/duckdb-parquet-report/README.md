# DuckDB + Parquet 按日期分区核对订单

## 适用场景

每日订单导出按日期积累。以下基础查询要求每个日期目录只有一套完整数据。同日多版并存请看[重导发布](#reexport)。财务只核对某一天时，让查询用目录上的日期过滤文件，再按渠道汇总明细。Parquet 保存列式数据，[DuckDB](../../docs/components/search-cache.md#duckdb) 在本机执行导出与读取。Hive 分区目录把日期编码成 `order_day=YYYY-MM-DD`，查询可从目录识别分区字段。

## 接入步骤

1. 在导出前确定业务日期和金额单位。实验将日期存为 `DATE`，金额存为整数分。
2. 使用 `COPY ... (FORMAT PARQUET, PARTITION_BY (order_day))` 生成按日期划分的目录。保持各分区的文件字段兼容。
3. 使用 `read_parquet(path, hive_partitioning = true)` 读取。用 `WHERE order_day = DATE '2026-11-24'` 限定日期，再按渠道计算 `count(*)` 与 `sum(amount_cents)`。用 `EXPLAIN` 检查文件扫描范围，核对计划中只需要的分区是否被选中。

## 本地验证

准备 Python 3.13 和可下载依赖的网络，从仓库根目录创建虚拟环境后运行。

```sh
python3.13 -m venv .venv-duckdb
.venv-duckdb/bin/python -m pip install -r labs/duckdb-parquet-report/requirements.txt
.venv-duckdb/bin/python labs/duckdb-parquet-report/verify.py
```

脚本把两天共五笔订单写入临时目录，确认生成两个日期分区。选择 11 月 24 日后，app 为 2 笔、4000 分，web 为 1 笔、700 分，查询计划应显示 `Scanning Files: 1/2`。验证范围为本地 Parquet 分区和金额汇总，真实导出保留、对象存储和大数据量下的性能由实际环境复核。

## 实测记录

2026-11-24 在 macOS 26.5 ARM64、Python 3.13.7 和 DuckDB 1.4.4 上运行实验，两个分区的 Parquet 文件均已生成。所选日期的两个渠道汇总与预期一致，DuckDB 的物理计划显示 `Scanning Files: 1/2`。

## 官方资料

- [DuckDB 1.4.4](https://github.com/duckdb/duckdb/releases/tag/v1.4.4) · [Parquet 读写](https://duckdb.org/docs/stable/data/parquet/overview.html)
- [Hive 分区读取与过滤](https://duckdb.org/docs/stable/data/partitioning/hive_partitioning.html) · [按列分区写出](https://duckdb.org/docs/stable/data/partitioning/partitioned_writes.html)

<a id="reexport"></a>
## 订单按天重导，旧文件还在，如何只展示一个完整版本？

在[订单日报发布](../../docs/scenarios/daily-sales-day-boundary.md#order-reexport)阶段使用独立 DuckDB 文件和专用空闲连接。保留旧分片便于复核，代价是额外的明细存储和事务内全量校验。

1. 上游按业务日提供不可变的本地文件列表、递增正整数版号以及独立控制数。路径来自受控导出目录，不接收用户随意指定的文件。新模板按顺序写入 business_day DATE、revision BIGINT、order_id VARCHAR、channel VARCHAR、amount_cents BIGINT。原分区演示缺订单号和版本，不能直接混用。
2. 调用 [publish(db, day, revision, files, expected_rows, expected_cents)](snapshot.py)。day 传 Python date。禁用 Hive 自动取列，逐文件核对结构，整批读入临时表。拒绝缺行、重复订单、错版、错日和空金额。每次由一个写入者执行，读取与校验期间禁止改写源文件。
3. 同一事务删除目标日并写入新版，异常则回滚。响应丢失时按原清单重跑，同版本用双向 EXCEPT 比明细。同版内容冲突需核实后另发高版本，不可盲目覆盖。未发布与零订单日按[独立发布记录](#empty-day)区分。

在仓库根目录的 Python 3.13 虚拟环境运行[分区回归](verify.py)和[重导验证](verify_snapshot.py)。

```sh
python3 -m pip install -r labs/duckdb-parquet-report/requirements.txt
python3 -B labs/duckdb-parquet-report/verify.py
python3 -B labs/duckdb-parquet-report/verify_snapshot.py
```

```text
same-day glob: 4 orders 3600 cents; previous publication: 2 orders 1900 cents
partial, duplicate, stale, equal-total conflict blocked; insert failure rolled back
reopened revision=2 orders=A,B cents=1700; reordered replay stable
```

2026-12-29，macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4，两轮合成订单写入真实临时 Parquet 与 DuckDB 文件。缺片时第一版仍为 1900 分。第二版成功后，同版把 B 换为同额 C 被拒。仅测试时为渠道添加唯一索引，让第三版插入两笔同渠道订单失败。重连后用 `SELECT revision, order_id, amount_cents FROM published ORDER BY order_id` 核对第二版 A 为 1000 分、B 为 700 分。未接真实导出、看板或多写者。

[Parquet 读取](https://duckdb.org/docs/1.4/data/parquet/overview.html) · [文件清单示例](https://duckdb.org/docs/1.4/data/multiple_files/overview.html) · [事务](https://duckdb.org/docs/1.4/sql/statements/transactions.html) · [1.4.4 读取实现](https://raw.githubusercontent.com/duckdb/duckdb/v1.4.4/extension/parquet/parquet_reader.cpp)

<a id="empty-day"></a>
## 重导变成零单时，怎样防止旧版重新出现？

[零单更正](../../docs/scenarios/daily-sales-day-boundary.md#order-empty)沿用上面的单写者与文件契约。零行文件本身不能证明属于哪一天。上游必须冻结并绑定日期、版本与文件清单。不要从导出结果或文件大小推断审批结论。

- 在已核实该清单的前提下调用 `publish(db, day, 2, files, 0, 0, empty_approval=EmptyApproval(day, 2))`。至少提供一个列定义完整的零行文件。这里的 EmptyApproval 仅传递外部决定，不负责鉴权或验证文件来源。非空版不得携带此参数。
- [发布实现](snapshot.py)把日期、版本、笔数和金额独立保存在 order_day_head。按 `SELECT business_day, revision, order_count, cents FROM order_day_head ORDER BY business_day` 查发布记录。建表前先完成初始化，查库异常不得当作零单。
- 旧库有明细却没有对应发布记录时拒绝更新。先停旧写入端，对照独立封账记录迁移或在新库重建，不混跑新旧程序。明细和发布记录同时丢失需外部备份恢复。此例未验证生产迁移。

从仓库根的 Python 3.13 虚拟环境运行[零单测试](verify_empty.py)与[重导回归](verify_snapshot.py)。

```sh
python3 -m pip install -r labs/duckdb-parquet-report/requirements.txt
python3 -B labs/duckdb-parquet-report/verify_empty.py
python3 -B labs/duckdb-parquet-report/verify_snapshot.py
```

```text
missing files, wrong approval and nonempty data blocked; v1 retained 700 cents
reopened v2 zero; next day unpublished; replay stable; stale and conflict rejected
v3 restored 001; missing head with existing detail blocked
```

2026-12-29，macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4。两轮使用临时 Parquet 和持久库，第 1 版在缺文件清单、错日、错版、金额非零及实际有行时保持 700 分。第 2 版确认清零，关闭连接再打开，旧版与同版冲突均未恢复明细。第 3 版恢复订单 001。另回归文件裁剪和写入失败回滚。未模拟断电或生产审批。
