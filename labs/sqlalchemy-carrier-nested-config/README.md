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

<a id="receipt"></a>
## 保存结果不明时如何查回原操作？

[配送路由场景](../../docs/scenarios/carrier-routing-edit.md#receipt)中，甲把 3 天改到 5 天后丢失响应，乙随后改到 8 天。只查现值无法判断甲的操作。需要追溯时使用 [save](audit.py) 和独立的 route_receipt 表。若只需拒绝过期修改，沿用上面的版本列即可。

1. 测试使用新库，导入 audit 后调用 Base.metadata.create_all。已有版本列的库须先迁移回执表，路由和请求号为联合主键。保持路由 ID 稳定且不复用。所有更新入口都应走此事务，历史缺口无法倒推。
2. 后台先鉴权，从可信身份取 actor。前端为一次确认生成唯一请求号并保存原参数。调用 `save(engine, "east", "A", "alice", 1, days=5)`。命令依次记录原版本、天数和备用仓开关，未改字段为 null。另存目标字段旧值、操作者和提交版本。不接受无变化请求。
3. SQLAlchemy 先按版本写路由，再写回执，SQLite 一起提交。回执失败时修复原因后原样重试。超时或竞争报错先回滚，开新事务查原号，核对身份和命令后才能返回历史版本。查不到时仍须核对当前版本，已变化就重新确认并换号。纠错也要以最新版本另提请求，不能直接覆盖后续修改。
4. 限制回执读写，至少覆盖重试及追溯周期。删掉记录会失去原结果。这里没有防篡改、批量写入保护或缓存刷新，未验真实网络故障和线上数据库。同号竞争另见[双连接测试](#parallel)。

从仓库根在独立虚拟环境执行[回归](verify_audit.py)，不要开启 Python 优化模式。

~~~sh
python3 -m pip install -r labs/sqlalchemy-carrier-nested-config/requirements.txt
python3 -B labs/sqlalchemy-carrier-nested-config/verify_audit.py
~~~

2026-12-29，macOS 26.5 arm64、Python 3.13.7、SQLAlchemy 2.1.9、SQLite 3.50.4。文件库触发器确认路由已写到第 2 版后阻断回执插入。独立会话核实回滚，移除触发器后重试，丢弃返回值，再次改版并断开连接池后重放。两轮均为

~~~text
receipt failure rolled back: v1 days=3 receipts=0
A replay=v2 current=v3 days=8 history=alice:3->5,bob:5->8
conflicts, stale form and no-op rejected: receipts=2
~~~

[官方事务示例](https://docs.sqlalchemy.org/en/21/orm/session_transaction.html)及上节版本冲突测试。

<a id="parallel"></a>
## 同一张配送配置表单同时提交两次，如何避免把重试当作别人改版？

在[配送路由编辑](../../docs/scenarios/carrier-routing-edit.md#parallel)页面为一次确认保留同一个请求号。两个请求都读到第 1 版，均准备把时限从 3 天改成 5 天。版本列限制只有一个更新生效。若只需要提醒重新加载，原 stage_edit 已够用。要让两次提交取得一致结果，使用上节的[事务回执](audit.py)。

1. 先鉴权，使用可信操作者标识。两次调用都传 `save(engine, "east", "A", "alice", 1, days=5)`。首次查询发现已有回执时仍按原规则比对。
2. 两个请求都未查到时，后写者可能遇到 StaleDataError。退出原事务后再用独立会话读同一路由和请求号，匹配才返回原版号。这个分支只查一次，不再执行更新。若同号改为 8 天或换了操作者，拒绝复用。换号却仍拿旧版提交则保留版本冲突。
3. 锁忙、连接中断及其他写入错误向上抛出，不能直接当成功。恢复后先核对原请求，别用新号盲重试。回执保留期应覆盖重试窗口。

在仓库根使用独立 Python 环境运行[并发验证](verify_parallel.py)及[回执回归](verify_audit.py)。

~~~sh
python3 -m pip install -r labs/sqlalchemy-carrier-nested-config/requirements.txt
python3 -B labs/sqlalchemy-carrier-nested-config/verify_parallel.py
python3 -B labs/sqlalchemy-carrier-nested-config/verify_audit.py
~~~

2026-12-29，macOS 26.5 arm64、Python 3.13.7、SQLAlchemy 2.1.9、SQLite 3.50.4，sqlite3 默认事务模式。测试用[执行事件](https://docs.sqlalchemy.org/en/21/core/events.html)让两个线程到达实际 UPDATE 后再一起放行。独立会话核对时限、版号和唯一回执。两轮分别输出

~~~text
20 races: UPDATE rowcounts 1/0, one receipt per route, winner replay stable
same command=5 double v2; changed command or actor=10 rejected; other key=5 stale
~~~

每轮 5 对同命令都返回第 2 版，10 对异内容或异操作者拒绝后写者，5 对不同编号仍报告版本冲突。每对更新行数分别为 1 和 0。未验其他数据库的锁等待、序列化失败或跨节点缓存。

<a id="route-cache"></a>
## 配送配置已提交，旧查询晚到会覆盖新版吗？

仅在同一进程、固定路由、版本只增且允许短暂旧读时使用。每条路由共用一个 [RouteCache](route_cache.py)。示例在授权后调用 `cache = RouteCache(engine, "east", 10)`，保存用 `cache.edit("A", "alice", 1, days=5)`，接单读 `cache.get()` 的 revision、days 和 west_fallback。

1. edit 复用[事务回执](audit.py)，保存成功后取已知版本最大值。回执重放不降版。保存失败不通知，版本冲突重读确认，提交结果未知用原号原参数核对。
2. 未命中用[新会话](https://docs.sqlalchemy.org/en/21/orm/session_basics.html)读完整快照，数据库查询期间不持缓存锁。回填时在锁内检查版本与期限，拒绝旧值后再试一次。数据库异常直接上抛，两次都拿不到可用结果则暂停接单，不回退旧配置。
3. 使用[单调时钟](https://docs.python.org/3/library/time.html#time.monotonic)，从查询开始计时，命中不续期。提交到通知之间仍有窗口。漏通知时可能读旧到过期，示例 10 秒须按可接受延迟调整。无法撤回已交给调用方的旧策略。回档、删后重建和多进程需另行处理。

沿用本页依赖，从仓库根运行[文件库测试](verify_cache.py)。

```sh
python3 -B labs/sqlalchemy-carrier-nested-config/verify_cache.py
```

2026-12-30，macOS 26.5 arm64、Python 3.13.7、SQLAlchemy 2.1.9、SQLite 3.50.4。两次均得到

```text
late v1 returned v2/5 days; replay and stale edit kept v3/5 days/fallback on
missed notice: t=9 v3; t=10 v4/7 days/fallback on
two expired reads: unavailable
```

真实线程在读到第 1 版后暂停，另一线程提交并缓存第 2 版，恢复后两方都读到 5 天。第 3 版打开备用仓后，旧回执不改缓存。直接写库模拟漏通知，用可控时钟推进到第 10 秒，读到第 4 版的 7 天并保留备用仓。慢读同样以可控时钟模拟，未测线上延迟和跨节点缓存。返回[配送路由编辑](../../docs/scenarios/carrier-routing-edit.md#route-cache)。

<a id="pg-notify"></a>
## 另一个接单进程如何及时读到新时限？

共用 PostgreSQL 主库、路由已存在且版本递增时，复用 [save](audit.py) 和 [RouteCache](route_cache.py)。本例使用固定表和专用监听连接，需要能创建函数与触发器。只要求最终看到最新策略，允许提交到刷新之间短暂旧读。

1. 在建表后通过一次迁移执行 [install](notify_routes.py)。UPDATE 语句级触发器发送空载荷 [NOTIFY](https://www.postgresql.org/docs/17/sql-notify.html)。提交后才可见，回滚不生效。通知只提示回查，多次变更可合并。
2. 接单进程用独立自动提交连接进入 subscribe，等 [LISTEN](https://www.postgresql.org/docs/17/sql-listen.html) 生效再读版本。poll 等待通知或超时，均用主库版本推进最低可用版号。其他路由的变更也会唤醒监听方，大量路由场景要评估回查成本。
3. 监听连接失效时由调用方暂停依赖新配置的接单，退避重建订阅并先补读。不要等待旧消息重发。保存应答不明时按原请求号重放。缓存刷新失败不撤销已提交配置。严格要求按最新策略履约时，仍需在业务事务内核对版本。

从仓库根在独立 Python 环境运行。需要非 root 账号、PostgreSQL 17.8 的 bin/initdb、bin/postgres 与 lib，使用对应版本的 pg_config。脚本复用[隔离实例启动器](../postgres-order-timeout-close/verify.py)，只启动临时回环实例。

```sh
python3 -m pip install -r labs/sqlalchemy-carrier-nested-config/requirements.txt -r labs/postgres-order-timeout-close/requirements.txt
python3 -B labs/sqlalchemy-carrier-nested-config/verify_notify.py "$(dirname "$(pg_config --bindir)")"
```

2026-12-30，macOS 26.5 arm64、Python 3.13.7、SQLAlchemy 2.1.9、psycopg 3.3.2、PostgreSQL 17.8。两次用已校验的临时发行包根目录作为上述脚本参数。[双进程测试](verify_notify.py)均输出

```text
rollback quiet; committed v2/5 days notified; replay quiet
offline v2; resubscribe v3/7 days without replay; live v4/9 days
temp_removed=True
```

初始 3 天。编辑子进程提交后接单端读到 5 天，回滚及同号重放的 200 毫秒观察期没有通知。主动关闭监听后改成 7 天，旧缓存仍为 5 天；重订阅即读到 7 天，后续在线变更读到 9 天。未测网络分区、重连调度、跨机复制与主库切换。返回[配送路由](../../docs/scenarios/carrier-routing-edit.md#pg-notify)。
