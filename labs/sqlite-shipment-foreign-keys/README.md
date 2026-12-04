# SQLite 发货明细外键：按连接开启并在提交时核对

## 这个组件在项目中解决什么问题

仓库导入有时先读到包裹，再读到它所属的运单头。希望同一批可以按这个顺序写入，但提交时不能剩下孤立包裹。SQLite 支持延迟外键校验；前提是每个实际写连接在事务开始前已开启外键。

## 怎么使用

1. 准备带 `sqlite3` 的 Python 3.9+。在每个连接创建时、事务外执行 `PRAGMA foreign_keys = ON` 并查询实际值是否为 1。连接池可使用初始化回调，不依赖另一个连接的配置。事务内设置可能不生效。
2. [示例](shipments.py) 给包裹表建立对运单主键的外键，声明 `DEFERRABLE INITIALLY DEFERRED`，给子表外键列加索引。在同一显式事务里先插包裹再补运单。提交时报错要明确回滚，不能将错误后的连接当成已收尾。
3. 上线前用 `PRAGMA foreign_key_check` 查旧库已有的孤立行。开启约束不会自动修复旧数据；根据真实运单信息查清原因再修，不自动补造主表记录。

```sh
python3 -B -m unittest discover -s labs/sqlite-shipment-foreign-keys -v
```

## 怎么核对结果

Debian 13 x86_64 云电脑、CPython 3.12.16、SQLite 3.53.1，实际创建、重新打开本机临时数据库。

| 场景 | 实测 |
| --- | --- |
| 包裹 501 先于运单 101 写入，同一事务补齐 | 提交后新连接读到配对行 |
| 包裹 502 缺运单，提交失败并回滚 | 新连接看不到 502 |
| 外键开启前的旧连接已留下孤立行 | 新连接能发现该行并拒绝新的孤立行，旧记录不会自行消失 |
| 事务内尝试打开外键 | 原连接仍关闭，重新初始化的连接则验证为 1 |

示例仅验证 SQLite 语义，不等同于 MySQL、PostgreSQL 或生产连接池行为。

- [SQLite 外键与延迟检查官方文档](https://www.sqlite.org/foreignkeys.html) · [foreign_key_check](https://www.sqlite.org/pragma.html#pragma_foreign_key_check) · [官方外键测试](https://github.com/sqlite/sqlite/blob/master/test/fkey1.test)
