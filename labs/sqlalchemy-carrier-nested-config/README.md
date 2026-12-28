# SQLAlchemy 保存嵌套路由 JSON：不要只改内存字典

## 这个组件在项目中解决什么问题

发货运营把东仓高优先级单的可用时限从 3 天改成 5 天。编辑页看到值已改、ORM 提交也没报错，但接单进程用新会话读取时还是 3 天。SQLAlchemy 的 `MutableDict` 可以跟踪 JSON 顶层字典变更，默认不会监听其内部字典的就地修改。

## 怎么使用

1. 准备 Python 3.12、SQLAlchemy 2.1.9 和自带 SQLite 驱动。模型用 [示例](verify.py) 的 `MutableDict.as_mutable(JSON)`；发货服务只从已提交的配置决定路线。
2. 修改嵌套值时，先复制完整配置（`deepcopy(dict(route.config))`），改副本，再赋给 `route.config` 并提交。先复制再改，避免先把原对象改掉，导致 ORM 比较时已没有差异。演示没有实现递归通知，也没有用每次写入都全量 UPDATE 的兜底。
3. 验收时用另一个新会话重读，不仅检查 Python 对象。多人编辑另看[页面版本和数据库版本](#revision)。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/sqlalchemy-carrier-nested-config/requirements.txt
.venv/bin/python -B labs/sqlalchemy-carrier-nested-config/verify.py
```

2026-12-08，Debian 13 x86_64 / CPython 3.12.16 / SQLAlchemy 2.1.9 实跑：就地嵌套写入内存可见 5，新会话却读 3；顶层开关提交后读到 true；改副本并赋值后实际持久化 5，同时保留开关；flush 后回滚另一笔 8，其他会话仍读 5。只验证 SQLite 文件和单编辑者持久化，不验证生产配置存储、并发合并或实际派单。临时 SQLite 文件随脚本清理。

[SQLAlchemy Mutation Tracking](https://docs.sqlalchemy.org/en/21/orm/extensions/mutable.html) · [官方 MutableDict 实现](https://github.com/sqlalchemy/sqlalchemy/blob/main/lib/sqlalchemy/ext/mutable.py)

<a id="revision"></a>
## 两位运营先后提交，怎样保住最新的备用仓开关？

[业务场景](../../docs/scenarios/carrier-routing-edit.md) · [版本模型和修改入口](edit.py) · [独立会话验证](verify_edit.py)

旧页面拿到第 1 版，另一人已在第 2 版打开备用仓。保存服务若重新读取第 2 版再写入旧表单，ORM 会按第 2 版更新成功。要把页面看到的版本一起传回，随后还要防加载与提交之间的竞争。

沿用上方依赖。在实验目录内调用下面的入口，engine 指向已建表的数据库。请求必须先完成鉴权，将仓库、用户可编辑范围和版本绑定。只允许一个明确的修改字段，拒绝原始整表单覆盖。

~~~python
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError
from edit import stage_edit

def save_days(engine, warehouse, page_revision, days):
    try:
        with Session(engine) as db, db.begin():
            row = stage_edit(db, warehouse, page_revision, days=days)
            db.flush()
            revision = row.revision
    except StaleDataError:
        return "reload", None
    return "saved", revision
~~~

事务退出成功后才能确认。要改备用仓则单独传 fallback 布尔值。修改前须保证库内 JSON 已符合示例结构。版本须为正整数，拒绝布尔值和数字字符串。相同值可能不产生 UPDATE，不承诺每次请求都递增版本。

这是独立建表样例。旧表上线前需要迁移并填充非空 revision，协调所有写入口按原版本条件更新且实际修改时推进版本。禁止绕过版本检查做批量覆盖或删行后复用旧编号与版本。遇到冲突先回滚重读，展示差异，重新确认后仅提交目标字段。响应丢失时先核实当前配置，不能从值相同断言是哪次写入成功。

在仓库根运行

~~~sh
.venv/bin/python -B labs/sqlalchemy-carrier-nested-config/verify_edit.py
~~~

2026-12-28，macOS 26.5 arm64、CPython 3.13.7、SQLAlchemy 2.1.9、SQLite 3.50.4 文件库。两轮均输出

~~~text
whole stale form saved through fresh session: fallback lost at v3
stale v1 rejected; confirmed v2 edit: v3 days=5 fallback=true
flush conflict rolled back; confirmed v4 edit: v5 days=8 fallback=false
~~~

实测使用本机 sqlite3 默认事务模式，两个会话按固定顺序交错提交。其他隔离级别下数据库也可能先报锁忙或序列化失败，应回滚后重读。未运行浏览器、线上数据库或跨节点配置刷新。

[版本列文档](https://docs.sqlalchemy.org/en/21/orm/versioning.html) · [官方版本冲突测试](https://raw.githubusercontent.com/sqlalchemy/sqlalchemy/rel_2_1_9/test/orm/test_versioning.py)
