# SQLite：发货状态同毫秒更正，导出不能复活作废运单

## 这个组件在项目中解决什么问题

仓库的离线导出工具用 SQLite 缓存包裹状态。P1 刚登记就作废，两次变化的业务时间同为 1000 毫秒。P2 同一毫秒改了运单号。导出预期只交接 P2 的新运单 `000022`。用 `MAX(effective_ms)` 搭配未聚合的状态和运单号，并列时可能仍导出 P1 和 P2 的旧号。

## 怎么使用

1. SQLite ≥3.37（例程用 STRICT），Python 3 自带 `sqlite3`，无需服务和额外依赖。用[表定义](schema.sql)在本地缓存按「账户＋包裹＋来源修订」保存记录，运单号保留为文本。同一修订不允许用另一内容覆盖。本例合同以业务时间为首要顺序，同毫秒由上游提供的修订号决定，不用本机插入号猜测先后。
2. 接入导出查询：[SQL](export.sql)先按**已授权账户**和业务时间截止筛输入，用 `ROW_NUMBER()` 按每个包裹的业务时间、修订号降序编号，再只导出第 1 行且状态为 READY 的包裹。先筛 READY 会在作废之后重新找到旧的 READY。最大时间回连也不能消除并列。
3. 调用时绑定 `account` 和整数 `cutoff_ms`，按包裹核对导出内容，不只数总条数。若上游只能提供秒或毫秒，且没有同一包裹内可信的排序依据，并列冲突应留待核对，不替上游任意选一条。

```sh
python3 -B labs/sqlite-shipment-export-revision/verify.py -v
PYTHONOPTIMIZE=1 python3 -B labs/sqlite-shipment-export-revision/verify.py -v
```

**2026-12-20 实测**：Debian 13 x86_64、CPython 3.12.16、SQLite 3.55.0；两种 Python 模式各通过 3 项断言。固定同一批记录，强制两种索引扫描时，错误 MAX 查询一边选中两条旧记录，另一边选中两条新状态，最大时间始终 1000。窗口查询移除正确排序的索引后仍只给 P2／000022。截止到 999 或 2000 分别为空；同号西仓的记录不影响东仓；冲突的同修订普通 INSERT 被拒，原导出不变。

这里只验证合成数据下的本地读侧，不修改承运商状态、生成实际交接文件或联调 MySQL。截止是业务生效时间，不表示历史上何时收到该记录；迟到的旧业务时间记录仍可改变重跑结果。若要复核原导出，另保留当时的输入版本或不可变发布快照。未验证索引性能、长期保留或上游缺版。

参考：[SQLite 聚合查询中的裸列](https://sqlite.org/lang_select.html#bareagg) · [窗口函数及 row_number 示例](https://www.sqlite.org/windowfunctions.html) · [SQLite 官方窗口测试](https://github.com/sqlite/sqlite/blob/master/test/window1.test)。
