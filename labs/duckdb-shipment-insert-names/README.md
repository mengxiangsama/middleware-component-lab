# DuckDB INSERT BY NAME：上游调换列顺序，不应调换件数和金额

**解决什么问题？** 物流报表把金额列挪到件数前面。两列恰好都是整数，默认按位置插入不会报类型错误，报表却会把 1690 分当 1690 件。

**怎么使用？** 先把暂存数据投影为明确的业务列名，再用 DuckDB 的 `INSERT INTO ... BY NAME`。必填列要定义约束；可选列允许缺失时写清默认策略。上游把列改名必须明确适配，不能把未知列悄悄当作正确输入。核对业务上的合计、主键范围与明细，而不只看插入成功。

```sql
INSERT INTO ledger BY NAME
SELECT tracking, amount_cents, units FROM incoming;
```

`BY NAME` 缺少可选列时用默认值；提供 `NULL AS source` 时仍是显式空值。它不负责检查输入列的语义/单位、字段值质量或重复业务事件，这些仍需要上游契约和目标约束。

## 最小运行

Python 3.12，DuckDB 1.5.0；脚本用一次性内存库。脚本把依赖下载到隔离的临时目录，结束即删除：

```sh
sh labs/duckdb-shipment-insert-names/verify.sh
```

两份示例运单按位置得到 1690 件、7 分，试验事务回滚；按名写入恢复 7 件、1690 分并保留文本 ID。误命名 `pieces` 或漏掉必填件数均拒绝，账表不变。另核对来源列未传为 `carrier`，显式 null 不会替成默认。未测试其他数据库、生产并发、真实导入或外站数据。

[DuckDB INSERT 与列顺序](https://duckdb.org/docs/current/sql/statements/insert)
