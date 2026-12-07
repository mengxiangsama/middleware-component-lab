# SQLite UPSERT：更新运单头，不要级联删掉已有包裹

## 这个组件在项目中解决什么问题

发货扫描回调只想把运单从“已接收”改成“已扫描”。但 `INSERT OR REPLACE` 遇到唯一冲突时会先删除冲突行；运单主键即便写回相同的值，旧头被删除时仍会触发包裹外键的 `ON DELETE CASCADE`。目标是更新状态和版本，保留原有两条包裹明细和总共 7 件商品。

## 怎么使用

1. 在每个使用 SQLite 的连接初始化时开启并核对 `PRAGMA foreign_keys = ON`。示例以 `tracking` 为唯一业务键，将包裹关联到运单头的内部主键；实际多承运商场景应按自己的唯一规则建键。
2. 回调只更新拥有的字段。对相同业务键用 `ON CONFLICT ... DO UPDATE` 原地更新，不改主键。用业务版本拒绝迟到的旧事件：

```sql
INSERT INTO shipment(id, tracking, rev, status) VALUES (?, ?, ?, ?)
ON CONFLICT(tracking) DO UPDATE
SET rev = excluded.rev, status = excluded.status
WHERE excluded.rev > shipment.rev;
```

3. 提交后从独立连接同时核对头的状态、包裹 ID 和件数。只看外键完整性或主键是否相同不够：级联删除后数据库仍可能没有孤立行。例程把同版本与更旧版本视为非更新，真实平台若允许同版本冲突，应另外校验并记录。

仓库根目录运行，需 Python 3 内含 sqlite3，SQLite 3.24.0+：

```sh
python3 -B labs/sqlite-shipment-upsert-preserve-parcels/verify.py
```

经 CPython 3.12.16 / SQLite 3.53.1 / Debian 13 x86_64 测试：两个真实文件库都由另一个连接核对。REPLACE 与 UPSERT 都能得到内部 ID 501、运单 `000021`、版本 2、已扫描，且外键检查均返回空；REPLACE 后包裹为 0、总数 0，UPSERT 后仍为 101/102、7 件；迟到版本 1 不改变结果。未验证其他数据库、真实承运方或生产连接池。

参考：[SQLite 冲突处理](https://sqlite.org/lang_conflict.html) · [SQLite UPSERT](https://sqlite.org/lang_upsert.html) · [SQLite 外键动作](https://sqlite.org/foreignkeys.html#fk_actions) · [SQLite 官方 UPSERT 测试](https://github.com/sqlite/sqlite/blob/master/test/upsert1.test)
