# Apache Arrow + DuckDB 通过进程管道汇总发货金额

发货导出进程分批拿到订单，统计进程需要用 SQL 汇总各仓已发货金额。Apache Arrow IPC 可以把带结构的列式批次写进进程管道，DuckDB 直接查询流里的记录。双方约定金额类型为十进制，`0.10` 和 `0.20` 在汇总后仍有两位小数。[Arrow IPC](https://arrow.apache.org/docs/python/api/ipc.html) · [DuckDB 查询 Arrow](https://duckdb.org/docs/stable/guides/python/sql_on_arrow)

| 组件 | 分工 |
| --- | --- |
| PyArrow 生产者 | 按统一 schema 生成 `RecordBatch`，通过标准输出写 Arrow IPC stream。 |
| PyArrow 读取器 | 从管道读取流的 schema 与后续批次。 |
| DuckDB | 注册 `RecordBatchReader`，按仓库过滤和聚合，返回十进制金额。 |

## 怎么接入

1. 在生产端定义字段和类型。发货号是 `int64`，金额用 `decimal128(12, 2)`。用 Python `Decimal` 构造金额，以同一 schema 构造所有批次。[PyArrow decimal128](https://arrow.apache.org/docs/python/generated/pyarrow.decimal128.html)
2. 用 `pa.ipc.new_stream(output, schema)` 打开标准输出，写入每个批次，退出上下文时关闭 stream。日志经标准错误输出。消费端调用 `pa.ipc.open_stream(input)`，拿到能按顺序读取批次的 reader。[PyArrow ipc.open_stream](https://arrow.apache.org/docs/python/generated/pyarrow.ipc.open_stream.html)
3. 在 DuckDB 中调用 `database.register("events", reader)`。在一次 SQL 查询中完成 `WHERE status = 'SHIPPED'`、分组和金额汇总。这个 reader 只扫描一次。需要再查时，可以重新打开源流，或先把数据持久化为表。[DuckDB RecordBatchReader](https://duckdb.org/docs/stable/guides/python/sql_on_arrow#apache-arrow-recordbatchreaders)

## 怎么运行和验证

准备 Python 3.12+ 和可下载依赖的网络。从仓库根目录运行。安装在临时环境，测试使用独立生产进程的 stdout 管道和内存 DuckDB。

```sh
(
    set -e
    work_dir=$(mktemp -d)
    trap 'rm -r -- "$work_dir"' EXIT
    python3 -m venv "$work_dir/venv"
    "$work_dir/venv/bin/python" -m pip install --no-cache-dir \
        -r labs/arrow-duckdb-shipment-stream/requirements.txt
    "$work_dir/venv/bin/python" -B labs/arrow-duckdb-shipment-stream/verify.py
)
```

2026-12-03 在 macOS ARM64、Python 3.13.7、Arrow 26.0.1 和 DuckDB 2.0.1 上实测。生产进程发送两批共六行。消费者核对实际 schema、两个批次里的发货号、金额结果及 SQL 类型。仅有待发货记录的 north 仓未进入结果。[实验脚本](verify.py) · [Arrow 26.0.1](https://github.com/apache/arrow/releases/tag/apache-arrow-26.0.1) · [DuckDB 2.0.1](https://github.com/duckdb/duckdb/releases/tag/v2.0.1)

| 仓库 | 发货号 | 发货单数 | 金额 |
| --- | --- | --- | --- |
| east | 101、104 | 2 | 0.30 |
| west | 102、105 | 2 | 12.35 |

两行的 `SUM(amount)` 类型均为 `DECIMAL(38,2)`。
