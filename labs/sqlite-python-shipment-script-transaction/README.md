# Python sqlite3：发货导入报错，不能留下半个已就绪批次

**解决什么问题：**离线工作台用 SQLite 保存发货批次和包裹。第二条数据不合格时，批次和第一条包裹都必须回滚，旧批次不受影响；修复后应可重试。Python 的旧式事务控制下，已有事务中调用 `executescript()` 会先提交，不能靠外层 `with db` 把它回滚。

**怎么使用：**将初始化脚本和业务导入分开。导入时用同一连接、同一个事务：先用参数化 `execute()` 写批次，再用参数化 `executemany()` 写包裹。让异常离开事务块后再处理，其他连接只能看到提交后的完整批次。不要拼接外部数据生成 SQL 脚本。

1. 准备 Python 3.12 或更新版本（标准库 `sqlite3`，本例明确选择 `LEGACY_TRANSACTION_CONTROL`）。
2. 从仓库根运行 `python3 -B labs/sqlite-python-shipment-script-transaction/verify.py`。脚本自己建两份临时数据库，分别验证反例和参数化方案。
3. 看独立连接的结果：反例报错后仍能读到 READY 和第一件记录（2 件）；参数化方案失败后新批次不存在，旧批次保留 1 件；修正重试后新批次两条合计 7 件，运单号 `000021` 与 `000022` 原样保留。

Debian 13、CPython 3.12.16、SQLite 3.53.1 本机实测。验证的是指定驱动的事务行为与跨连接可见性，不代表其他 Python 连接模式都有相同预提交行为；不含并发写压力、真实运单或服务。退出自动清理临时库。

[Python sqlite3 executescript](https://docs.python.org/3.12/library/sqlite3.html#sqlite3.Cursor.executescript) · [SQLite 事务](https://www.sqlite.org/lang_transaction.html) · [CPython 驱动实现](https://github.com/python/cpython/blob/3.12/Modules/_sqlite/cursor.c)
