# DuckDB：最新修订已清空运单号时，不回填旧值

**解决什么问题？** 订单 A 原来有运单号 `000021`，重新打单前已经撤掉旧单，修订 2 的追踪号是 `NULL`。报表用 `arg_max(运单号, 修订号)` 汇总却返回旧号，旧面单因此看起来仍有资格下发。

**怎么用？** 对来源定义为「完整状态」的事件，以每单唯一、单调的修订号排序，用 `arg_max_null(tracking_id, revision)` 读取最新修订的值（包括明确的空值），同时保留修订号来区分「已知无面单」和「没有上报过」。

## 最小接入

1. 导入订单主表和完整态修订表。运单号用 VARCHAR 保留前导零，为 `(order_id, revision)` 建唯一约束并要求正修订号。不用可能同毫秒的写入时间代替顺序。
2. 执行 [project.sql](project.sql)。先从修订表按订单聚合，保留 `max(revision)` 和对应追踪号；再左连完整订单范围。普通 `arg_max` 在这里仅作错误对照。
3. 「无当前面单」不能按最近一个非空值回填；「暂无历史」也不等于已撤销。若来源是缺键表示「不改」的增量 PATCH，先[按字段出现的修订还原状态](../duckdb-shipment-patch-presence/README.md#duplicate-tracking)；不要直接把缺键当显式 NULL。若还要读取多个同版本的字段，可以按同一个确定序取整行。

## 运行和对照

需要 Python 3.12 或 3.13、pip 与 DuckDB 1.4.4 的 wheel。以下命令只写临时依赖，数据在内存，不访问生产库：

```sh
sh labs/duckdb-shipment-cleared-label/verify.sh
```

| 订单 | 来源 | 实测 |
| --- | --- | --- |
| A | 000021 → 显式清空 | 普通聚合错误回旧号；保空聚合返回 NULL，修订 2 |
| B | 同一时间的修订 1、2 | 读取修订 2 的 000052 |
| C | 没有修订 | NO_HISTORY |
| D | 首次上报无运单号 | NO_CURRENT_LABEL，修订 1 |

2026-12-07 在 Debian 13 x86_64、CPython 3.12.16、DuckDB 1.4.4 实测。2026-12-19 在 macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4 用相同命令复测。反向导入得到同样结果，重复修订被约束拒绝。普通聚合有两个看似可用的运单，新规则只剩 B 的一个。范围仅限嵌入式 DuckDB 和合成全量修订，不测试对外发货或生产迁移。

[发货列表的全量与增量选型](../../docs/scenarios/shipment-header-pagination.md#tracking-patches) · [DuckDB 聚合函数](https://duckdb.org/docs/stable/sql/functions/aggregates) · [DuckDB 1.4.4](https://github.com/duckdb/duckdb/tree/v1.4.4)。
