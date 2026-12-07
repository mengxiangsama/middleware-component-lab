# PostgreSQL：一批库存含同 SKU 多版本，先选一条再 UPSERT

**解决什么问题：** 同一批次含东仓 SKU `000042` 修订 12、13 和重复的 13。如果直接 `INSERT … ON CONFLICT DO UPDATE`，同一条目标库存会被一条语句更新多次，PostgreSQL 返回 SQLSTATE 21000，旁边合法的西仓行也没落库。

**怎么使用：** 用临时暂存表接收带 `warehouse, sku, revision, units` 的快照；事务内先确认同仓同 SKU 同版本的库存一致，并拒绝与已保存同版本冲突的数据。再选每组最高版本，并在更新时比对已落库版本。保留仓库列和文本 SKU，不能按 SKU 只留一条或把前导零去掉。

```sql
WITH chosen AS (
  SELECT DISTINCT ON (warehouse, sku) warehouse, sku, revision, units
  FROM incoming ORDER BY warehouse, sku, revision DESC
)
INSERT INTO stock (warehouse, sku, revision, units)
SELECT warehouse, sku, revision, units FROM chosen
ON CONFLICT (warehouse, sku) DO UPDATE
SET revision = excluded.revision, units = excluded.units
WHERE excluded.revision > stock.revision
RETURNING warehouse, sku, revision, units;
```

这是快照覆盖，不适合把相同 SKU 的扣减流水直接去重。检查同版本的一致性后，同版本同值出现多次才可合并。本例为单写者；多写者环境应设计同批版本校验和锁/事务隔离、重试协议，不能把两次查询之间的竞态当成已经验证。

```sh
sh labs/postgres-stock-batch-revision-merge/verify.sh
```

需要 Linux x86-64、非 root、Python 3/pip、curl、unzip、tar。脚本校验官方上游打包方发布到 Maven Central 的嵌入 PostgreSQL 17.8.0 构件，在新建回环实例使用 psycopg 3.3.2；独立连接核对已提交状态。原始写法失败且东仓保持修订 11/1 件；正确合并后东仓修订 13/7 件、西仓修订 8/5 件。重投、晚旧版影响 0 行；同版本不同量整批拒绝，且不改变其它仓。不是生产联调或 MySQL 语义。

[PostgreSQL INSERT 与 ON CONFLICT](https://www.postgresql.org/docs/17/sql-insert.html) · [SELECT DISTINCT ON](https://www.postgresql.org/docs/17/sql-select.html) · [上游冲突回归测试](https://github.com/postgres/postgres/blob/REL_17_STABLE/src/test/regress/sql/insert_conflict.sql)
