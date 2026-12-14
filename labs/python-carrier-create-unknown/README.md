# 承运商已创建运单，但 HTTP 应答丢了

## 这个组件在项目中解决什么问题？

HTTP 写请求断开时，对方可能已经创建运单。发货任务换 Worker 后如果换号再下单，可能为同一票生成第二张运单。查回两个不同号码时，还要避免进程重启后把有争议的结果当成成功。

## 怎么使用？

1. 使用 Python 3.12+ 标准库和 SQLite 3.37+（`STRICT` 表），无需账号、Docker 或 pip。跨进程例程支持 macOS 和 Linux。保持 Python 断言开启。每票使用一个稳定的外部订单号，一笔销售单分两次发货时分别建立意图。
2. 在数据库先将本次意图从 `READY` 条件更新为 `UNKNOWN` 并提交，才发第一次创建。后续请求及接管只按已存的同一引用查询。生产也需核对商户、承运渠道和正向/退货等引用作用域。本示例只向本机回环服务发请求。
3. 针对网关成功、业务失败的两层结果单独判断；重复号只提示查原单。查不到、短时不可见、临时错误或应答缺主单时，不记成功，也不自动新建。按类型读取主、子、签回运单，不靠返回顺序。历史规范表格写字符串、示例给整数；夹具两种都验证，实际按渠道版本规范化。
4. 查单确认后，在本地按原意图条件写入 `WAYBILL_CREATED`。恢复时调用 `reconcile()`，有[未解决的回执冲突](#conflict-review)就返回 `REVIEW_REQUIRED`，停止自动推进。交运和平台回写各自需要独立证据。

```sh
python3 -B labs/python-carrier-create-unknown/verify.py
```

[示例](verify.py)在回环地址用真实 Python HTTP 客户端和服务端，客户端用真实 SQLite 保留本地意图。合成承运端先存再断开：第一次创建后，本地仍未知；先查到空、再查到 503，仍为未知；后续查到原号，只执行过一次创建。第二票返回 HTTP 200、外层成功但业务 `8016`，同引用查单才落运单。错单号、缺主单均拒绝，子单先于主单仍正确归类。两个真实本机组件联动，外部承运端行为是夹具，不是顺丰沙箱。未模拟进程宕机、并发承运商写入或真实交接。

2026-12-08，Debian 13 x86_64、CPython 3.12.16、SQLite 3.53.1。示例退出后关闭回环服务和连接，临时库自动删除。

## 同一引用的两份在途回执冲突

**解决什么问题？** 两个查询 Worker 都在本地尚为 `UNKNOWN` 时发出查单，返回同一引用但不同运单号。先到的回执已经落库后，第二份条件 UPDATE 影响零行；如果只检查状态已经是 `WAYBILL_CREATED` 就报告成功，会把冲突静默当作幂等重放。

**建议怎么使用？** 在同一 SQLite 事务里条件更新，然后读取该引用的状态和已存完整运单集合。按主单、子单、签回单分别排序，只有完整规范化运单集合相同才返回 `True`；不同则返回 `False`，保留原快照。类型的整数/字符串形式沿用既有等价规则，运单号按原字符串精确比较，不去掉空格、不改大小写。已存快照也解码并排序比较，兼容旧版按接收顺序保存的数据，不重写历史快照。

这只比较分类运单集合，不逐字段比较整个渠道响应。下面的历史验证覆盖已在途的第二份回执及显式复核。原版拒绝冲突后没有留下记录，重开数据库仍会返回 `FOUND`。现已增加[持久化冲突记录和重启检查](#conflict-review)。本例不会主动轮询已确认意图去发现渠道后来改号。

2026-12-09 在 macOS 26.5 ARM64、CPython 3.13.7、SQLite 3.50.4 运行同一命令，使用真实临时 SQLite 和回环 HTTP 合成承运端。两个查询线程各用自己的 SQLite 连接先读到 `UNKNOWN`，分别取得两份合法 HTTP 回执；Barrier 确认两份都在任何入账前到达，Event 让 A 先提交，B 随后尝试入账并拒绝冲突回执。独立新连接读取仍是 A 的主单和完整集合：

```text
Two query threads each observed UNKNOWN and obtained real HTTP replies before writes: A accepted=True, conflicting B accepted=False; independent SQLite snapshot keeps parent-A
HTTP receipt replay: reordered lists and int/string types=True; changed parent/child/return=False; original snapshot unchanged
Legacy unsorted stored snapshot: same normalized waybill set=True; raw snapshot unchanged
```

原流程的提交后断连、空与 503 保持未知、8016 查原单、错引用/缺主单拒绝和两票分类同时回归。此处没有模拟进程恢复、真实承运商并发写入、外部平台回写或真实顺丰权限。成功和断言失败都经 `finally` 结束本例 HTTP 服务及查询线程，关闭 SQLite 连接，最后核对监听 socket 关闭、临时库目录删除；不创建 JAR、容器、镜像或共享缓存。

官方依据：[SQLite 条件 UPDATE](https://sqlite.org/lang_update.html) · [SQLite 事务](https://sqlite.org/lang_transaction.html)。

[场景和接入建议](../../docs/scenarios/carrier-create-unknown.md) · [Python HTTP 服务端](https://docs.python.org/3.12/library/http.server.html) · [Python HTTP 客户端](https://docs.python.org/3.12/library/urllib.request.html) · [SQLite 事务](https://sqlite.org/lang_transaction.html)

<a id="conflict-review"></a>

## 运单冲突已被拒绝，进程重启后还要核查吗？

**需要。** 先保留已登记的运单 A 和矛盾回执 B，并暂停自动处理。仅凭已登记 A 不能判断哪份回执正确。旧版在两份回执到达后启动新进程，实测只读到 `intent` 表并返回 `FOUND`。新版把“这份回执和原记录相同吗”与“这票可以继续吗”分开判断。

| 接入位置 | 行为与边界 |
| --- | --- |
| [建表与接收回执](verify.py) | `create_schema()` 创建临时新库。接入旧库时先按其中的 DDL 增加 `receipt_conflict`，无需覆盖原意图。示例的 `ref` 在单个承运商账号内唯一，多账号项目应将渠道、账号一起纳入查询和唯一键。 |
| `accept()` | 先校验引用、业务结果和分类。在同一个写事务里条件登记首份快照、读回并比较。有效但矛盾的回执保留原快照、规范化新集合和首次记录时间。`(ref, incoming)` 唯一，相同冲突重放不产生新行。同号但列表顺序或类型整数/字符串表示变化时，仍按原规则判等。 |
| `recovery_status()` 与 `reconcile()` | 一条查询同时读取意图和冲突记录。开始恢复和每次查单返回后都检查。A 再次匹配时 `accept()` 可以返回 `True`，整票仍返回 `REVIEW_REQUIRED`。未解决前不继续查询、不换号创建。待核查记录只追加，本例不自动解除。 |
| 写入出错 | 事务失败向调用方抛错。保留同一份回执，修复写入故障后重放，禁止以换号下单代替。若冲突提交前进程退出且上游无法重投，数据库无法还原丢失的回执。 |

从仓库根运行以下命令。第一条检查分类、去重和回滚，第二条检查强停后的恢复。两者都会在退出前清理临时数据库，直接核对输出即可。

```sh
python3 -B labs/python-carrier-create-unknown/verify.py
python3 -B labs/python-carrier-create-unknown/verify_restart.py
```

2026-12-14 在 macOS 26.5 ARM64、CPython 3.13.7、SQLite 3.50.4 实测，两条命令各连续通过三次。[跨进程测试](verify_restart.py)在 WAL 模式下先取得 A，第二个进程按原引用查单，收到 B 之前先提交 A。B 落库后子进程返回待核查，此时对该子进程发出 SIGKILL。新进程重开同一文件，仍能读到原 A 与冲突 B。该票合计仅两次回环查询，重启后没有额外请求。另一次受控测试用 SQLite 触发器使证据插入中止，确认异常上抛、原快照不变，移除故障后在内存中保留的同一回执可重试。

```text
PASS evidence write: injected ABORT surfaced, original unchanged; same receipt retried twice -> 1 conflict for second reference
PASS conflict review: reordered B + matching A -> 1 pending, REVIEW_REQUIRED; 3 distinct changes -> 4 rows; no create/query; unrelated leg FOUND
PASS conflict commit -> SIGKILL -> fresh worker REVIEW_REQUIRED; A kept, B recorded once; 2 queries total, no create or extra query; unrelated leg FOUND
```

该检查只覆盖**已经提交**的冲突，不重新校验全部历史快照，也无法追溯撤回此前的 `FOUND` 或已经发生的交运。SQLite 和回环 HTTP 均实际运行，承运端为合成夹具。未验证持久化回执收件箱、人工裁决与解锁、跨主机接管、掉电或真实渠道。参考 [SQLite UPSERT](https://sqlite.org/lang_upsert.html)、[隔离语义](https://sqlite.org/isolation.html)、[触发器 RAISE](https://sqlite.org/lang_createtrigger.html)、[Python SQLite 事务控制](https://docs.python.org/3.13/library/sqlite3.html#transaction-control)。

<a id="worker-killed"></a>

## 下单 Worker 被强停，新进程怎样只查原单？

**解决什么问题？** 发货进程有可能在承运商已创建、回复还没到时被重启。也可能在自己提交意图之后、还没发请求时就死掉。两种情况，新进程第一次查到的结果都可能是空，不能据此决定补单。

**建议怎么用？** 给每一票固定的承运引用。第一次网络调用前，在数据库中把该票从 READY 条件更新为 UNKNOWN 并提交，只有改到一行的进程能首次发送。重启后，读取同一份持久状态，对 UNKNOWN 只按原引用查询。验证回执的原引用与分类运单后，才更新到 WAYBILL_CREATED。已经确认且无已知冲突的结果直接回放，有冲突则暂停核查。长期未知要设置查询间隔、总期限和人工核对，不自动生成新引用。

| 运行路径 | 状态与真实调用 |
| --- | --- |
| 承运端应用了请求，挡住响应时杀下单子进程 | SQLite 已有 UNKNOWN；新进程第一次查空仍 UNKNOWN，下一进程查到后登记原主单和子单。调用总数：**1 次创建、2 次查单**；已登记后再次恢复不访问承运端。 |
| 本地提交 UNKNOWN 之后、任何网络调用之前杀子进程 | 新进程读到 UNKNOWN，按原号查询一次仍为空；**0 次创建、1 次查单**，仍待核对。只有测试驱动知道它确实没发送；业务进程不从空结果推断。 |

```sh
python3 -B labs/python-carrier-create-unknown/verify_restart.py
python3 -B labs/python-carrier-create-unknown/verify.py
```

[跨进程验证代码](verify_restart.py)复用 [原意图写入、查单与分类回执](verify.py)。有持久化状态的小规模单机服务可用这里的 SQLite；现有 Java/MySQL 多实例建议把同样的 READY→UNKNOWN 条件写、固定引用和回执保存放在业务库，领取、租期或代次另按[发货任务超时重领](../../docs/scenarios/shipment-task-lease-recovery.md)设计。跨机器续跑需要共享状态，这次的 SQLite 演练不是 MySQL、Broker、任务租约或集群联调。只有渠道协议和可见性实证允许时才考虑同号重发；本例不这么做。

2026-12-12 01:00 北京时间，Debian 13 x86_64、CPython 3.12.16、SQLite 3.53.1/WAL，本机 HTTP 合成承运端保持运行。Linux 实际 SIGKILL 两个实验 Worker，新启动的进程通过同一临时 SQLite 文件找到状态；无数据库断电、承运端重启、真实顺丰、远端平台回写或跨主机测试。标准库即可运行；实验启动的进程、端口和临时数据库由脚本关闭/删除。参考 [SQLite 事务](https://sqlite.org/lang_transaction.html)、[SQLite 隔离](https://sqlite.org/isolation.html)与 [WAL 官方测试源码](https://github.com/sqlite/sqlite/blob/master/test/wal.test)。
