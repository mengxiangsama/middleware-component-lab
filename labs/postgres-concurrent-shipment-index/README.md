# PostgreSQL：并发建唯一索引失败，不要把同名索引当成功

**解决什么问题**：要给运单表加“商家内运单号唯一”。历史重复会让并发建索引失败，但留下同名无效索引；只重跑 `IF NOT EXISTS` 可能没有报错，却没把约束建好。

**怎么使用**：发布前查重和核对业务记录，在独立的非事务迁移步骤执行 `CREATE UNIQUE INDEX CONCURRENTLY`。发布门禁检查 `pg_index.indisvalid`、预期定义和实际行为。实验需要 Linux x86_64 非 root、Python 3/pip、curl、unzip、tar/xz、SHA-1 工具，不用 Docker，脚本安装并清理临时的 PostgreSQL 17.8：

```bash
sh labs/postgres-concurrent-shipment-index/verify.sh
```

## 接入数据库迁移

先核对真实表是否有同商家重复的运单；下列语句适用于本例表结构。处理历史重复需要按业务核对，不按行号批量盲删。迁移前也要计划如何约束仍在写入的旧版本。

```sql
SELECT merchant, shipment_id, count(*)
FROM shop.shipment
GROUP BY merchant, shipment_id
HAVING count(*) > 1;

CREATE UNIQUE INDEX CONCURRENTLY ux_shipment_merchant_no
ON shop.shipment (merchant, shipment_id);

SELECT indisvalid, indisready, pg_get_indexdef(indexrelid)
FROM pg_index
WHERE indexrelid = to_regclass('shop.ux_shipment_merchant_no');
```

只在确认是本次失败留下、没有其他依赖且经过迁移评估时，清理对应对象后再跑并发构建。本例用 `DROP INDEX CONCURRENTLY shop.ux_shipment_merchant_no` 清掉失败对象。并发创建和并发删除分别作为事务块之外的命令执行。不要仅凭索引名或命令退出成功放行；无效的唯一索引在其他失败阶段仍有可能执行唯一性检查，不要依据本例推断所有失败都不影响写入。

## 核对业务结果

真实 PostgreSQL 中，M1 的 `000021` 有两行；构建返回 SQLSTATE `23505`，目录显示 `indisvalid=false, indisready=false`。再次执行 `IF NOT EXISTS` 没报错，状态仍没变。修复已知的合成重复、移除失败对象并重建后，两标志均为 true。同一商家的重复写入被拒，不同商家仍能各自写入 `000021`。不测试运行中的 Java 迁移框架、构建期间并发业务写负载或真实表规模。

[CREATE INDEX](https://www.postgresql.org/docs/17/sql-createindex.html) · [pg_index](https://www.postgresql.org/docs/17/catalog-pg-index.html) · [DROP INDEX](https://www.postgresql.org/docs/17/sql-dropindex.html)
