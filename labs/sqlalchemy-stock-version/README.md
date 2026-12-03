# SQLAlchemy 用版本列拦住过期库存更新

两个操作员可能都基于库存 10 件发起预留。第一笔已扣减 3 件时，第二笔仍拿着旧的 10 件。如果直接保存旧对象计算出的余额，前一笔更新可能被覆盖。SQLAlchemy ORM 可以把对象的版本一并放进更新条件，检测过期数据并让业务重新读取库存。

| 组件 | 在项目中的用法 |
| --- | --- |
| SQLAlchemy ORM | 在模型映射中指定 `version_id_col`，更新单条 ORM 对象时校验原版本。 |
| SQLite | 使用真实表记录 SKU、可用单位数和版本列，按条件执行更新。 |
| 发货应用 | 接到 `StaleDataError` 后回滚失败事务，重新读取余额，再决定本次预留能否执行。 |

## 接入步骤

1. 在 [模型](stock.py) 中定义非空版本列，并用 `__mapper_args__ = {"version_id_col": version}` 指定跟踪字段。在常规 ORM 写入经 `Session.flush()` 时，SQLAlchemy 在更新条件中包含旧版本值。
2. 正常预留通过 `Session.get()` 读取库存对象，计算新值再提交。并发导致版本不同而影响零行时，ORM 抛 `StaleDataError`。
3. 对失败会话调用 `rollback()`，重新加载库存，按最新数据判断是否重试。本例验证的是逐个 ORM 对象写入，使用直接 SQL 或批量 UPDATE 时要在相应写入里处理版本条件。

## 运行与验证

实测 Python 3.13、SQLAlchemy 2.1.9 和文件模式 SQLite。不需要数据库服务。

```sh
cd labs/sqlalchemy-stock-version
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -B -m unittest -v test_stock_version
```

[测试](test_stock_version.py) 让两个会话分别保留版本 1 的对象。每次关键提交后从新的会话复核持久化的数据，结束后临时库自动删除。

| 步骤 | 库存 | 版本 |
| --- | ---: | ---: |
| 初始化，两边都读取对象 | 10 | 1 |
| 东仓预留 3 件并提交 | 7 | 2 |
| 西仓用版本 1 预留 4 件，ORM 拒绝 | 7 | 2 |
| 西仓回滚并读到最新版本，再次预留 4 件 | 3 | 3 |

## 官方资料

- [SQLAlchemy ORM 版本计数器](https://docs.sqlalchemy.org/en/21/orm/versioning.html)
- [SQLAlchemy Session 的提交与回滚](https://docs.sqlalchemy.org/en/21/orm/session_basics.html)
