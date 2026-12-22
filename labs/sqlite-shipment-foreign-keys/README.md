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

<a id="batch-returning-receipts"></a>

## 批量登记包裹：先提交，再返回每行回执

**解决什么问题？** 仓库上传的第 2、9 行要拿到各自的包裹 ID。不能用 Python 的 `executemany(... RETURNING ...)` 批量取回执；[驱动文档](https://docs.python.org/3.12/library/sqlite3.html#sqlite3.Cursor.executemany)不承诺返回结果。本例两种版本甚至在第一行已进入事务、第二行未执行时就报错，不能看到异常便接着提交。

**怎么用？** Python `sqlite3` 以明确的事务边界编排，SQLite 保存包裹与 `(batch_id,line_no)` 唯一键。用普通 `executemany` 批量入库，再在同一事务按批号、原文件行号回查业务明细和 ID。提交成功才向调用者返回；失败立即回滚。重试先校对原批内容，相同返回原回执，不同拒绝。若选择逐条 `execute(... RETURNING ...)`，也要读完每次结果并等整批成功提交；延迟外键失败时，已经得到的 ID 不是回执。不要猜连续 ID，也不要用行号位置替代保存的来源行号。

```sh
# Python 3 + SQLite 3.37+（示例用 STRICT），无需安装外部依赖
python3 -B labs/sqlite-shipment-foreign-keys/batch_receipts.py
```

[建表、导入与双连接断言](batch_receipts.py) · [SQLite RETURNING](https://sqlite.org/lang_returning.html) · [延迟外键](https://sqlite.org/foreignkeys.html#fk_deferred)。2026-12-23 在托管 Debian 13 x86_64 上，两套 CPython 3.12.16／SQLite 3.55.0 与 CPython 3.13.5／SQLite 3.46.1 都验证：错误路径报错后本事务能见 1 条，独立连接 0 条，回滚无残留；正确路径返回第 2/9 行各自 ID，原样重试不增行。提交外键失败时已读到临时 ID 3，回滚后没有包裹；补齐运单重试才返回 2 条。本例限定不可变批次、小批和单个导入连接，不验证生产文件、网络回执或驱动的其他版本。
