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

<a id="nested-release"></a>

## 批量发货：子页写完不能提前回执

**解决什么问题？** 一批文件可先导入包裹、后收到运单头。内层 `SAVEPOINT` 的 `RELEASE` 能成功，但整批仍可能因为缺运单在外层提交失败。若以释放内层保存点作为收货完成，下游会看到一个实际未入库的批次。

**怎么使用？** 让导入协调器明确拥有外层事务。在其中分段写包裹、运单和本批回执；保存点只用来组织阶段，不发送成功信号。等外层提交成功后才确认，或让独立连接消费同事务写入的回执。外键校验失败后可能仍在事务中，明确回滚再重试。若函数在没有 `BEGIN` 的连接上自己开第一个 `SAVEPOINT`，其 `RELEASE` 会承担提交和延迟外键校验，不能假定两种调用上下文相同。

运行上面的 unittest 命令，新增 [两个保存点对照](test_nested_release.py) 会创建独立本机数据库及观察连接。Debian 13.7 x86_64、CPython 3.12.16、SQLite 3.55.0，两次实测：内层释放后写连接已见包裹和回执各一条，观察连接仍为 0；外层提交报外键错误，回滚后仍为 0。同一批补运单后重试，观察连接才见 101/501 和唯一回执。没有外层事务时，最外层 `RELEASE` 直接报错。未验证外部发货、跨进程消息投递或已成功后再次重传。

参考：[SQLite 延迟外键](https://www.sqlite.org/foreignkeys.html#fk_deferred) · [SAVEPOINT](https://www.sqlite.org/lang_savepoint.html) · [SQLite 官方外键测试](https://github.com/sqlite/sqlite/blob/master/test/fkey1.test)。
