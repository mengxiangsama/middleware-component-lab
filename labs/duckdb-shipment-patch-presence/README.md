# DuckDB：增量发货事件中区分没带运单号与明确清空

## 这个组件在项目中解决什么问题

发货增量只发送变更字段。订单 A 是打包备注变了，没有带运单号，旧号应保留；订单 B 明确发送 `"tracking": null`，旧号必须撤下。订单 C 撤号后又只改备注，不得复活旧号。对所有事件直接取最新值，或习惯性跳过所有 NULL，分别会犯这两个错误。

## 怎么使用

1. 和来源确认规则：**缺键不改、JSON null 清空、字符串替换**。业务主键加单调修订号唯一，运单号始终按字符串；若来源承诺每条是完整状态，用[全量状态教程](../duckdb-shipment-cleared-label/README.md)。
2. 保留事件原始字段存在性，不要在入库时把缺键和 JSON null 都转换成同一个 SQL NULL。先用 `json_exists` 筛曾更新这个字段的事件，再用 `arg_max_null` 保留最新更新的值和相应修订号。全订单修订和运单字段修订分别保存。
3. 展示端区分从未接到事件、接到事件但从未报告运单、已明确清空和当前有号；明确清空时不从历史回填。

查询核心见 [project.sql](project.sql)：

```sql
max(revision) AS order_rev,
max(revision) FILTER (WHERE json_exists(payload, '$.tracking')) AS tracking_rev,
arg_max_null(json_extract_string(payload, '$.tracking'), revision)
  FILTER (WHERE json_exists(payload, '$.tracking')) AS tracking
```

从仓库根目录运行，需 Python 3.12、pip 和 DuckDB 1.4.4 的 wheel，脚本仅在临时目录安装，不接生产库：

```sh
sh labs/duckdb-shipment-patch-presence/verify.sh
```

| 订单 | 末次状态（订单修订 / 运单修订 / 值） |
| --- | --- |
| A 只改备注 | 2 / 1 / 000021 |
| B 撤号 | 2 / 2 / NULL |
| C 撤号再加备注 | 3 / 2 / NULL |
| D 尚无事件 | NULL / NULL / NULL |
| E 有事件，从未上报运单 | 2 / NULL / NULL |
| F 替换旧运单 | 2 / 2 / 000072 |

实测 Debian 13 x86_64、CPython 3.12.16、真实 DuckDB 1.4.4：倒序载入相同，冲突修订和数字类型运单均拒绝。不是通用 JSON 合并或同步协议，不假定任何承运商、平台的实际数据约定；重传去重和其它字段仍须按合同处理。若历史被截断，应先装载可靠基线。

参考：[DuckDB JSON 提取与存在检查](https://duckdb.org/docs/stable/data/json/json_functions) · [DuckDB 聚合函数](https://duckdb.org/docs/stable/sql/functions/aggregates) · [DuckDB 1.4.4 JSON 实现](https://github.com/duckdb/duckdb/tree/v1.4.4/extension/json)
