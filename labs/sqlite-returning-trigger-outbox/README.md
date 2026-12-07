# SQLite RETURNING：用 AFTER 触发器算出的件数写入发货事件

**解决什么问题？** 旧系统在写包裹行后由数据库触发器把包装数换算为件数。写入接口拿到的 `INSERT ... RETURNING` 有行号，却可能是触发器修改前的件数。若直接拿这个值写待发事件，发货明细和下游事件就不一致。

**怎么用？** 把 `RETURNING` 用来取这类不被触发器改动的主键，读完并关闭语句，再用同一事务按主键查询最终业务字段。用查询结果写入 outbox，确认事务提交后才允许投递端读取。没有旧触发器约束的新系统，可考虑直接在写入语句里计算或使用适合的生成列，不必为此新引入触发器。

## 接入与数据流

运单和 SKU 均用字符串；SKU `000042` 每包有 4 件，仓库登记 3 包。旧表 `pieces` 初值为 0，`AFTER INSERT` 将其更新为 12。

1. 开启事务。参数化插入发货行，消费并关闭 `RETURNING id, pieces` 的结果。只用稳定的 `id` 定位后续业务字段。
2. 同连接查 `SELECT pieces FROM shipment_line WHERE id=?`，这里读取的是触发器实际写入的 12。把 `line_id, pieces` 写到 outbox 并提交。异常则回滚。
3. 发送端用另一个连接读取已提交的 outbox。验收对账同时核对明细和事件的件数，而不是只检查两边各有一条记录。

```sql
BEGIN;
INSERT INTO shipment_line(shipment_no, sku, packs)
VALUES (?, ?, ?) RETURNING id;
SELECT pieces FROM shipment_line WHERE id = ?;
INSERT INTO outbox(line_id, pieces) VALUES (?, ?);
COMMIT;
```

## 运行示例

需 Python 3 和 SQLite ≥ 3.35，Python 自带的 `sqlite3` 即可。完整表结构、触发器、独立读连接和两条运单都在 [verify.py](verify.py)。

```sh
python3 -B labs/sqlite-returning-trigger-outbox/verify.py
```

| 写法 | RETURNING 件数 | 明细最终件数 | outbox 件数 |
| --- | ---: | ---: | ---: |
| 直接写回调值，运单 000031 | 0 | 12 | 0（错误） |
| 按返回行号重读，运单 000032 | 0 | 12 | 12 |

两次提交之前，独立读连接均读取不到相应 outbox 行；提交之后才比较了落盘结果。用真实 SQLite 验证，不涉及生产数据库、外部消息发送或投递去重。这里只保证准确记录待发内容，不提供“恰好一次”投递。

参见 [SQLite RETURNING：限制](https://sqlite.org/lang_returning.html#limitations_and_caveats) 与 [SQLite 官方测试](https://github.com/sqlite/sqlite/blob/master/test/returning1.test)。
