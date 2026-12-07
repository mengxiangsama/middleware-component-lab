# ClickHouse：算发货重试率时，不要把事件数当运单数

**解决什么问题：**一条运单可能重试两次，也可能还没有任何状态事件。把状态数组直接展开后计算重试率，两次重试会被当成两张运单，空数组的运单还会从分母消失。预期判断三张运单中只有一张重试，另有一张仍未上报事件。

**怎么使用：**在已确定一行一运单的明细上，用 `countIf(has(codes,'RETRY'))` 算受影响运单数，`count()` 算分母，`countIf(empty(codes))` 数无事件运单。[查询](query.sql)不展开数组。如果还要列事件明细，可另做 `LEFT ARRAY JOIN` 保留空运单，区分默认占位和真实事件；算运单数仍按业务主键精确去重，不数展开行。

1. 准备 Linux x86_64、Python 3.12、pip。仓库根运行 `sh labs/clickhouse-shipment-array-grain/verify.sh`，临时安装 chDB 与固定引擎包。
2. 对照：普通展开得 4 条事件、2 次重试、仅 2 张可见运单。左展开得 5 行（有 1 行默认空字符串占位）、3 张运单、1 张有重试。
3. 最终运单粒度的指标为：总数 3，重试 1，未上报 1。若业务源有多版本或快照重复，先按完整业务键归并至一行一单，不能把这个前提省掉。

Debian 13 / chDB 4.5.1 / 内嵌 ClickHouse 26.11.1.1，合成状态数组与内存业务表。未连接线上或验证老版本、分布式执行及资源开销；仓库没有发货上报，不表示没有待处理运单。

[ClickHouse ARRAY JOIN](https://clickhouse.com/docs/sql-reference/statements/select/array-join) · [arrayJoin 函数](https://clickhouse.com/docs/sql-reference/functions/array-join) · [上游说明与示例](https://github.com/ClickHouse/docs-reference/blob/master/docs/en/sql-reference/statements/select/array-join.md) · [chDB 官方仓库](https://github.com/chdb-io/chdb)
