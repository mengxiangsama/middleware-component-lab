# SQLAlchemy 保存嵌套路由 JSON：不要只改内存字典

## 这个组件在项目中解决什么问题

发货运营把东仓高优先级单的可用时限从 3 天改成 5 天。编辑页看到值已改、ORM 提交也没报错，但接单进程用新会话读取时还是 3 天。SQLAlchemy 的 `MutableDict` 可以跟踪 JSON 顶层字典变更，默认不会监听其内部字典的就地修改。

## 怎么使用

1. 准备 Python 3.12、SQLAlchemy 2.1.9 和自带 SQLite 驱动。模型用 [示例](verify.py) 的 `MutableDict.as_mutable(JSON)`；发货服务只从已提交的配置决定路线。
2. 修改嵌套值时，先复制完整配置（`deepcopy(dict(route.config))`），改副本，再赋给 `route.config` 并提交。先复制再改，避免先把原对象改掉，导致 ORM 比较时已没有差异。演示没有实现递归通知，也没有用每次写入都全量 UPDATE 的兜底。
3. 验收时用另一个新会话重读，不仅检查 Python 对象。并发编辑整块 JSON 要另外做乐观锁或有条件更新；这不是合并冲突或跨会话缓存刷新方案。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/sqlalchemy-carrier-nested-config/requirements.txt
.venv/bin/python -B labs/sqlalchemy-carrier-nested-config/verify.py
```

Debian 13 x86_64 / CPython 3.12.16 / SQLAlchemy 2.1.9 实跑：就地嵌套写入内存可见 5，新会话却读 3；顶层开关提交后读到 true；改副本并赋值后实际持久化 5，同时保留开关；flush 后回滚另一笔 8，其他会话仍读 5。只验证 SQLite 文件和单编辑者持久化，不验证生产配置存储、并发合并或实际派单。临时 SQLite 文件随脚本清理。

[SQLAlchemy Mutation Tracking](https://docs.sqlalchemy.org/en/21/orm/extensions/mutable.html) · [官方 MutableDict 实现](https://github.com/sqlalchemy/sqlalchemy/blob/main/lib/sqlalchemy/ext/mutable.py)
