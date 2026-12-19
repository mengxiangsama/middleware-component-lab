# 承运商已创建运单，但 HTTP 应答丢了

## 这个组件在项目中解决什么问题？

HTTP 写请求断开时，对方可能已经创建运单。发货任务换 Worker 后如果换号再下单，可能为同一票生成第二张运单。查回两个不同号码时，还要避免进程重启后把有争议的结果当成成功。

## 怎么使用？

1. 基础 HTTP 例程使用 Python 3.12+ 标准库和 SQLite 3.37+（`STRICT` 表），无需账号、Docker 或 pip。[重投例程](#receipt-redelivery)另需 NATS Server 和 nats-py。跨进程例程支持 macOS 和 Linux。保持 Python 断言开启。每票使用一个稳定的外部订单号，一笔销售单分两次发货时分别建立意图。
2. 在数据库先将本次意图从 `READY` 条件更新为 `UNKNOWN` 并提交，才发第一次创建。后续请求及接管只按已存的同一引用查询。生产也需核对商户、承运渠道和正向/退货等引用作用域。本示例只向本机回环服务发请求。
3. 针对网关成功、业务失败的两层结果单独判断；重复号只提示查原单。查不到、短时不可见、临时错误或应答缺主单时，不记成功，也不自动新建。按类型读取主、子、签回运单，不靠返回顺序。历史规范表格写字符串、示例给整数；夹具两种都验证，实际按渠道版本规范化。
4. 查到有效回执，先[持久化收件并按序处理](#receipt-inbox)，再按原意图条件写入 `WAYBILL_CREATED`。恢复时调用 `reconcile()`，有[未解决的回执冲突](#conflict-review)就返回 `REVIEW_REQUIRED`，停止自动推进。交运和平台回写各自需要独立证据。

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

<a id="intent-recovery"></a>

## 已创建的主单被覆盖，或旧备份把任务改回待创建

**解决什么业务问题？** 同一承运引用已经收到主单 A。业务表恢复了旧内容，收件箱仍保留 A。重启后如何拦住错号、再次开单和第二条相互矛盾的匹配记录？

**建议怎么使用？** 复用[现有发货意图与收件箱](verify.py)。让恢复读取、首次发送资格和应用回执三处都核对本票证据。只需本地持久状态时使用 SQLite。已有异步复查还要核对[消息收件关联](#receipt-redelivery)，不能拿队列清空来证明主单正确。见[场景与取舍](../../docs/scenarios/carrier-create-unknown.md#intent-recovery)。

### 接入和处理

1. 用 `create_schema()` 在独立空库建表。每票在 `intent` 预存稳定的 `ref`、销售单、分票序号、`READY` 和空快照。用 `start(db, base, ref)` 发起创建。示例只用合成承运端。`mark_unknown()` 先取得 SQLite 写事务，确认该票仍为待创建、没有快照、收件或冲突，提交 `UNKNOWN` 后才发送。返回 `NO_CREATE` 表示这次没有取得发送资格，接续时按整票状态处理。
2. `recovery_status()` 用一条查询看同一份已提交数据。以业务表为起点，左连接本票收件箱，用 `COUNT(b.seq)` 区分没有回执和有一条未处理回执。仅在恰好一条 `MATCH` 时取它核对主单、子单和签回单集合。号码保留原字符串，允许旧快照的数组顺序不同。空快照、重复键、多个匹配、已处理的冲突或快照不一致均不能报 `FOUND`。
3. 重启调用 `reconcile()`。真正未决且无矛盾的票可按原号限次查询。若有积压，`drain()` 取得写事务后再次核对。旧状态与已有证据矛盾时，不把后来的 B 套到退回未知的意图上，不消耗待处理项，也不把 A 的旧匹配当成本次接受成功。数据库忙或提交失败应先重读，再有限重试本地处理，不重新发起创建。
4. `REVIEW_REQUIRED` 时先暂停交运，独立核对承运账号、原引用、渠道凭据和备份。旧单仅有快照时必须等可核对的原回执。实验中的恢复写入只还原夹具。如果原 A 恢复后还留有 B，重放结果仍是冲突。若 A 与 B 本身确有争议，需人工裁决，不能直接删掉冲突记录解除暂停。

### 命令与结果

在仓库根目录用 Python 3.12+ 和 SQLite 3.37+，开启断言。前三条均只用标准库、回环地址和临时库。

```sh
python3 -B labs/python-carrier-create-unknown/verify_evidence.py
python3 -B labs/python-carrier-create-unknown/verify.py
python3 -B labs/python-carrier-create-unknown/verify_restart.py
```

2026-12-19，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4。用[原版](https://github.com/mengxiangsama/middleware-component-lab/blob/9b5d5805fd86709fb14a9342545beb0f9e8ee7c0/labs/python-carrier-create-unknown/verify.py)和修订版分别在临时 WAL 库注入局部覆盖。原版主单改成 B 后仍返回 `FOUND`，恢复为 `READY` 后同一引用收到两次创建请求，退回 `UNKNOWN` 再收到 B 后出现两条 `MATCH`。新版[逐项断言](verify_evidence.py)按新连接重读业务表和有序收件记录。核对退出码 0 和以下输出。

```text
PASS changed/missing/broken snapshot -> REVIEW_REQUIRED; restore A -> FOUND
PASS READY rollback with prior MATCH -> NO_CREATE; 1 create, 0 queries per leg
PASS UNKNOWN rollback -> B pending; two MATCH rows held; restore A -> MATCH + CONFLICT
PASS missing MATCH held; matching receipt restores leg two only; no extra HTTP
```

另按[隔离依赖和命令](#receipt-tools)运行 [verify_delivery.py](verify_delivery.py)。真实本机 NATS Server 2.15.3、nats-py 2.13.0 和 SQLite 联调。第二票回执已确认、两类积压均为零，单独改写该票主单后 `ticket_status()` 返回 `REVIEW_REQUIRED`。还原后只有第二票恢复，第一票原冲突保留。

```text
PASS ACK pending=0, waiting=0: changed snapshot held; restore original -> FOUND on that leg only
```

回归覆盖原回环查询、冲突、强停、消息重投、错票隔离、发布确认丢失、流换代和坏回执处理。两条路径分别联调，未对接真实承运商或验证 HTTP 到消息流的交付。收件箱必须按需要核对的期限保存。此检查只反映读取时点，无法发现所有本地记录一起回退、替代外部凭据或撤销已经交运的包裹。旧表升级、跨机接管、人工解锁和生产写入压力未验证。

参考 [SQLite 事务](https://www.sqlite.org/lang_transaction.html)、[快照隔离](https://www.sqlite.org/isolation.html)、[聚合函数](https://www.sqlite.org/lang_aggfunc.html)、[Python sqlite3](https://docs.python.org/3.13/library/sqlite3.html)和 [JetStream 消费者](https://docs.nats.io/nats-concepts/jetstream/consumers)。

<a id="conflict-review"></a>

## 运单冲突已被拒绝，进程重启后还要核查吗？

**需要。** 先保留已登记的运单 A 和矛盾回执 B，并暂停自动处理。仅凭已登记 A 不能判断哪份回执正确。旧版在两份回执到达后启动新进程，实测只读到 `intent` 表并返回 `FOUND`。新版把“这份回执和原记录相同吗”与“这票可以继续吗”分开判断。

| 接入位置 | 行为与边界 |
| --- | --- |
| [建表与接收回执](verify.py) | `create_schema()` 创建临时新库。接入旧库时须补齐 `receipt_conflict` 和[收件箱及索引](#receipt-inbox)，无需覆盖原意图。示例的 `ref` 在单个承运商账号内唯一，多账号项目应将渠道、账号一起纳入查询和唯一键。 |
| `accept()` | 先校验引用、业务结果和分类。在同一个写事务里条件登记首份快照、读回并比较。有效但矛盾的回执保留原快照、规范化新集合和首次记录时间。`(ref, incoming)` 唯一，相同冲突重放不产生新行。同号但列表顺序或类型整数/字符串表示变化时，仍按原规则判等。 |
| `recovery_status()` 与 `reconcile()` | 一条查询同时读取意图、冲突记录和待处理回执。开始恢复和每次查单返回后都检查。A 再次匹配时 `accept()` 可以返回 `True`，整票仍返回 `REVIEW_REQUIRED`。未解决前不继续查询、不换号创建。待核查记录只追加，本例不自动解除。 |
| 写入出错 | 事务失败向调用方抛错。保留同一份回执，修复写入故障后重放，禁止以换号下单代替。尚未完成首次收件提交就退出，数据库无法还原丢失的回执。若已收件，重启时从原库重试。 |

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

这次历史验证只覆盖**已经提交**的冲突。[后续实测](#intent-recovery)增加了意图与匹配回执的核对，也无法追溯撤回此前的 `FOUND` 或已经发生的交运。SQLite 和回环 HTTP 均实际运行，承运端为合成夹具。当时未测的[持久化回执收件箱](#receipt-inbox)已单独实测。人工裁决与解锁、跨主机接管、掉电和真实渠道仍未测。参考 [SQLite UPSERT](https://sqlite.org/lang_upsert.html)、[隔离语义](https://sqlite.org/isolation.html)、[触发器 RAISE](https://sqlite.org/lang_createtrigger.html)、[Python SQLite 事务控制](https://docs.python.org/3.13/library/sqlite3.html#transaction-control)。

<a id="receipt-inbox"></a>

## 查到不同运单，写冲突记录前进程就退出了怎么办？

**业务目标**　已记下 A，又收到 B。即使查单进程消失，也要让接手的 Worker 知道还有一份回执没处理，不能只看原单已创建就继续发货。旧版在写冲突失败后只能靠内存里的 B 重试。本次以 `806a6e7` 为对照，触发证据插入失败再强停，重开时 A 在、冲突数为 0，旧版返回 `FOUND`。

**接入建议**　在单机小规模服务的查单响应处理处调用 [`accept()`](verify.py)，恢复入口调用 `reconcile()`。同一引用下每份不同的有效分类快照单独排队。多一次本地提交和额外存储，换取跨进程重放能力。若已有可靠上游能在处理提交前一直重投原始回执，可选择由它保管，但仍要在业务侧阻止有待处理回执的票继续交运。这里没有联调消息队列。

| 时机 | 本地处理与核对 |
| --- | --- |
| 初始化 | 新库运行 `create_schema()`。已有意图和冲突表的库需先按其中 DDL 新增 `receipt_inbox` 和 `pending_receipts` 索引，再切换所有读写入口。跨进程用例启用 WAL。未测试线上迁移。 |
| 收件 | `stage_receipt()` 核对成功状态、原引用、运单分类和唯一主单。对已发起的票，按 `(ref, incoming)` 唯一保存排序后的分类快照。B 不能覆盖 A，重复 B 返回原序号。提交前不能向上游确认已收。 |
| 处理 | `drain()` 在 `BEGIN IMMEDIATE` 后按本票的 `seq` 取出全部未处理项。`apply_pending()` 首次登记或比较分类快照，冲突证据和 `outcome` 同事务提交。每份回执记为 `MATCH` 或 `CONFLICT`，不在事务中发 HTTP。 |
| 重启 | `recovery_status()` 同时读取意图、未处理项和冲突。有待处理记录先报 `PENDING_RECEIPT`。`reconcile()` 先处理再复读。仍有积压、写失败或 `REVIEW_REQUIRED` 都不能自动放行。锁忙或暂时写失败时退出本次处理，恢复写入后限次重试原引用。若仍失败，保留待处理项并人工排查。 |

从仓库根执行下列两条命令。需要 Python 3.12+、SQLite 3.37+、Linux 或 macOS，保留断言。无需外部配置。退出码均应为 0。脚本自动查表并清理临时库，在输出中核对以下五行。

```sh
python3 -B labs/python-carrier-create-unknown/verify.py
python3 -B labs/python-carrier-create-unknown/verify_restart.py
```

```text
PASS B inbox insert ABORT with A on file -> FOUND; redeliver B -> REVIEW_REQUIRED
PASS inbox insert ABORT -> UNKNOWN; redelivered A + B + B -> 2 receipts in order, 1 conflict, no HTTP
PASS inbox commit -> SIGKILL: A kept, B pending, 0 conflicts; PENDING_RECEIPT
PASS before commit SIGKILL and outcome ABORT: conflict + outcome rolled back; B pending
PASS inbox recovery -> SIGKILL -> restart: REVIEW_REQUIRED, A kept, B recorded once; 2 queries total, 0 creates
```

**2026-12-14 实测**　macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4，两条命令各连跑三次。前两行是首次入箱失败的对照。已有 A 时，B 未能保存，单看数据库仍会得到 FOUND，重新提供 B 后才进入核查。原本没有回执时状态仍为 UNKNOWN。因此调用方必须上抛收件错误、停止推进，不可把之前的成功当作放行依据。后三行来自[跨进程用例](verify_restart.py)中同一票的真实回环 HTTP 和 SQLite/WAL。第一次查到 A，第二次查询仍在途时登记 A。收到 B 后，在收件提交后、写完冲突和处理结果但尚未提交、恢复提交后依次强停各自的子进程。独立读连接在第二次强停前后均看到 `MATCH / NULL`、0 条冲突。另用触发器中止写结果，同样回滚。新进程仅凭原库恢复为 `MATCH / CONFLICT`、1 条冲突，保持 A，另一票仍为 `FOUND`。

只测单机同库、单承运账号、合成承运端。收件箱保存的是分类快照，不含原始签名报文。首次提交前丢失的回执仍依赖上游重投或人工核查。已持久发布的回执另见 [JetStream 重投与关联](#receipt-redelivery)。状态只反映当前已提交的证据，不能阻止检查后新到的回执与实际交运竞争。未测掉电、跨主机接管、真实顺丰、保留期清理、人工解锁或平台回写。

[SQLite 3.50.4](https://sqlite.org/releaselog/3_50_4.html) · [事务和写锁](https://sqlite.org/lang_transaction.html) · [WAL](https://sqlite.org/wal.html) · [同版本 WAL 测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/wal.test) · [Python 子进程](https://docs.python.org/3.13/library/subprocess.html#subprocess.Popen.kill) · [返回场景](../../docs/scenarios/carrier-create-unknown.md#receipt-inbox)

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

<a id="receipt-redelivery"></a>

## 冲突回执还没进 SQLite，怎样原样重投？

**解决什么业务问题？** 已经登记主单 A，另一份复查结果 B 到了消费者，却在第一次 SQLite 提交前停机。原有恢复逻辑只能读到 A。此时重查渠道未必还能拿到 B，改用新引用开单还可能造成重复交运。

**建议怎么使用？** 当复查结果已能可靠写入 JetStream 时，先为本票登记一次待收复查，让消息服务保留响应，直到收件和关联都持久化。若上游只返回一次 HTTP 应答且未保存副本，消费者无法补回发布前就丢失的内容。若回执已在 [SQLite 收件箱](#receipt-inbox)，直接从本地恢复即可。

### 业务接入位置

本例限定单承运账号、每票一次预先声明的额外复查。第一份 A 已入账。三个测试票各有独立的稳定引用。[例程](verify_delivery.py)复用 [`verify.py`](verify.py) 中的回执校验、分类判重与核查逻辑。

1. **发起复查之前**，在同一 SQLite 文件的 `expected_reply` 为该票登记一行。绑定尚未完成、登记缺失或收件关联不完整时，统一暂停。旧的 `recovery_status()` 只知道本地已有回执，走此路径的业务方应改读 `ticket_status()`。
2. **查单适配器**把返回内容发到 `carrier.recheck`。合成输入从这里开始。发布取得 PubAck 后，`bind_publication()` 把原复查对应的票号绑定到流名和流序号，绑定不可覆盖。消费端不能用报文自报的订单号来选择该写哪张票。若消费早于绑定，先不确认，等绑定完成后处理重投。
3. **消费端**从文件流 `RECEIPTS` 的持久拉取消费者 `intake` 取消息。用流名和流序号找预登记的票号，再用 `stage_receipt()` 校验引用、主单与分类号码并提交收件。下一笔事务将收件行号写回登记表，只允许首次关联或重放同一行。两个提交之间退出，原消息重投可找到同一行。写失败时向上抛错，保留未确认状态。
4. **消息确认和整票核查**分开。关联提交后才调用 `ack_sync()`。即使 ACK 丢失，重投也复用原行。业务读取时，`ticket_status()` 核对本票与收件行，再调 `resume()` 处理积压。回执有分歧则保留原快照和冲突，转人工核查。消息已确认、主单已创建都不能证明实际交运。

使用 `AckExplicit` 逐条确认。为复现中断，例程设 `AckWait=1.5s`、`MaxAckPending=1`。实际需按最长处理时间和重试预算配置。原例程故意不确认错引用，单条上限会阻塞后续投递。可另启用[已绑定错票隔离](#wrong-ticket)。其余无法分类的报文仍需告警、限制重试并保留该票的暂停状态。

<a id="receipt-tools"></a>

### 最小运行与结果核对

Python 3.12+、SQLite 3.37+，保持断言开启。已安装下列版本时，在仓库根目录执行 `python3 -B labs/python-carrier-create-unknown/verify_delivery.py "$(command -v nats-server)"`。程序自行启动本地进程，监听 `127.0.0.1` 随机端口，使用临时存储，不连接已有服务。macOS arm64 可用下列命令在临时目录准备依赖，依次运行[原重投](#receipt-redelivery)、[错票隔离](#wrong-ticket)、[发布确认遗失后补绑](#lost-puback)、[按物理流收件](#qualified-intake)、[坏回执隔离](#malformed-receipt)和[发送前强停恢复](#saved-before-send)。

```sh
(
  set -eu
  test "$(uname -s)/$(uname -m)" = Darwin/arm64
  d=$(mktemp -d "${TMPDIR:-/tmp}/carrier-install-XXXXXXXX")
  trap 'rm -rf -- "$d"' EXIT
  pkg=nats-server-v2.15.3-darwin-arm64
  curl -fsSL --max-time 60 "https://github.com/nats-io/nats-server/releases/download/v2.15.3/$pkg.tar.gz" -o "$d/archive"
  (cd "$d" && printf '%s  archive\n' a7e25e32247024449e32dcb7129ff416dca3a2cd569fe3c205603ecf8fe5f810 | shasum -a 256 -c -)
  tar -xzf "$d/archive" -C "$d" "$pkg/nats-server"
  printf '%s\n' 'nats-py==2.13.0 --hash=sha256:0513dbf63ea0abf2131e273cd02004a7a9b0c93670cdea46722b43f7495b7705' > "$d/requirements.txt"
  python3 -m pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: --no-deps --no-compile --require-hashes --target "$d/lib" -r "$d/requirements.txt"
  "$d/$pkg/nats-server" -v
  PYTHONPATH="$d/lib" python3 -B labs/python-carrier-create-unknown/verify_delivery.py "$d/$pkg/nats-server"
  PYTHONPATH="$d/lib" python3 -B labs/python-carrier-create-unknown/verify_quarantine.py "$d/$pkg/nats-server"
  PYTHONPATH="$d/lib" python3 -B labs/python-carrier-create-unknown/verify_publication.py "$d/$pkg/nats-server"
  PYTHONPATH="$d/lib" python3 -B labs/python-carrier-create-unknown/verify_intake_generation.py "$d/$pkg/nats-server"
  PYTHONPATH="$d/lib" python3 -B labs/python-carrier-create-unknown/verify_malformed.py "$d/$pkg/nats-server"
  PYTHONPATH="$d/lib" python3 -B labs/python-carrier-create-unknown/verify_resume.py "$d/$pkg/nats-server"
)
```

**2026-12-15 实测**，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4/WAL、NATS Server 2.15.3、nats-py 2.13.0。独立进程分别在收件前、收件提交后但关联前、关联提交后但 ACK 前报告到达指定位置，父进程随后对该子进程发送 SIGKILL 并核对退出状态。第一次中断后还正常停止 NATS，复用原存储重新启动，没有重新发布 B 或重建消费者。

```text
PASS seq=1 delivery=1 killed before inbox: old FOUND, held AWAITING_RECEIPT
PASS server restart: file stream has 1 message, durable consumer still owes 1 ACK
PASS delivery=2 killed after inbox: one pending B, missing link holds ticket
PASS delivery=3 killed after link: SQLite recovery before ACK -> REVIEW_REQUIRED
PASS seq=1 delivery=4 ACK pending=0: A unchanged, B stored once, 1 conflict, review held
PASS matching leg: unbound + inbox ABORT held, delivery=3 -> 1 canonical row, FOUND
PASS wrong reference: no ACK, pending=1, no new row on either leg
PASS server stopped and temporary store removed
```

- **票 1** 只发布一份 B。流序号一直是 1，投递计数为 1、2、3、4。第一次旧查询仍返回 `FOUND`，新入口等待。第二次已有 B，关联未提交，仍等待。第三次能在未 ACK 时恢复冲突。第四次确认后，待确认数降为 0，重读仍为 `REVIEW_REQUIRED`，A 原文不变，B 只有一条冲突记录。
- **票 2** 复查也返回原运单。首次先于绑定，第二次用 SQLite 触发器中止收件写入，两次都不确认。去掉故障后第三次复用原收件行，整票为 `FOUND`，票 1 仍暂停。
- **票 3** 消息绑定到票 3，正文却写票 2。既不污染票 2，也不把票 3 的旧结果当作复查成功。此时仅这条消息待确认，退出后删除隔离存储。

此验证覆盖单机、固定流及一票一次额外复查。未覆盖消息发布前的丢失、PubAck 遗失后的自动补绑、流删除重建、保留期耗尽、主机掉电、跨机并发、真实渠道或交运动作。多次复查须另有稳定的复查编号和完整范围。发现缺失或无法确认归属时先暂停，不能凭最大序号或消息积压量清零解除。原 HTTP 用例单独回归，两段未做真实承运商端到端联调。

[NATS 消费者与重投](https://docs.nats.io/nats-concepts/jetstream/consumers) · [Server 2.15.3](https://github.com/nats-io/nats-server/releases/tag/v2.15.3) · [nats-py 2.13.0 示例](https://github.com/nats-io/nats.py/blob/v2.13.0/README.md) · [SQLite 冲突处理](https://sqlite.org/lang_upsert.html) · [返回场景](../../docs/scenarios/carrier-create-unknown.md#receipt-redelivery)

<a id="wrong-ticket"></a>

## 一份错票回执让后面的运单都收不到，能跳过吗？

**解决什么业务问题？** 复查甲票时拿到了一份格式完整的回执，里面的 `orderId` 却属于乙票。两票原先都已登记主单。直接按正文入账会污染乙票，直接确认会让甲票失去复查证据。当消费者只有一个待确认名额时，反复重投甲票还会让乙票自己的消息一直排队。

**建议怎么使用？** 对已有可信发布绑定、允许各票独立推进的服务，按原始投递位置保存错票，再释放消息名额。甲票在核查完成前不得交运或换号重建。这个选择需要独立的隔离存储和人工处理。若只需在写库失败后继续处理原回执，用[原有收件与重投](#receipt-redelivery)即可。

### 接入和恢复

1. [查单适配器和消费者](verify_delivery.py)沿用预登记、发布确认和原票绑定。每票只复查一次，固定账号、主题、流及持久消费者。先在同一 SQLite 库建好 `prepare()` 中的 `receipt_quarantine` 表。旧库需先迁移表结构，示例中的 `prepare()` 用于新建测试库。
2. 在取消息处调用 `await receive(db, msg, isolate_mismatch=True)`。先用流名和序号找甲票，验证唯一字段、成功标志、非空引用及[完整的主子运单分类](verify.py)。只有引用不同且其余校验通过才尝试隔离。引用相同而运单改变仍走原收件箱与冲突处理。默认关闭隔离，便于复跑原对照。
3. `quarantine()` 在 `BEGIN IMMEDIATE` 后重查甲票状态、绑定和未关联条件。按 `(stream, position)` 保存原票、报文字节与原因。首次写入和重投都要核对留存内容，事务成功结束后才调用 `ack_sync()`。失败时保留消息。证据与新报文不同则保留原件并停下核查。
4. 交运前调用 `ticket_status(db, ref)`。单看本地旧主单的 `recovery_status()` 仍可能是 `FOUND`。隔离的票保持 `QUARANTINED`，不填成功关联。人工应核对原发布凭证、商户和承运商原始记录。真实回执可能含个人信息，需限制原文访问和保留期，避免写入普通日志。

### 运行与核对

使用 Python 3.12+、SQLite 3.37+、nats-py 2.13.0 和 NATS Server 2.15.3，保持 Python 断言开启。macOS arm64 可直接用[上方隔离安装命令](#receipt-tools)运行两组测试。已备好依赖时从仓库根执行以下命令。

```sh
python3 -B labs/python-carrier-create-unknown/verify_quarantine.py "$(command -v nats-server)"
```

[实测脚本](verify_quarantine.py)使用回环随机端口、文件流和 SQLite WAL。消费者设 `AckExplicit`、`AckWait=1.5s`、`MaxAckPending=1` 以便观察阻塞。检查退出码为 0，以下是关键输出。

```text
PASS unbound held; seq=1 redelivered, ack_pending=1 pending=1, seq=2 waiting
PASS delivery=3 insert rolled back, no evidence, no ACK
PASS delivery=4 SIGKILL after quarantine commit, before ACK; old FOUND held
PASS delivery=5 one quarantine row; seq=2 FOUND, ack_pending=0 pending=0, seq=1 QUARANTINED
PASS same reference, different waybill -> REVIEW_REQUIRED, one conflict, all originals unchanged
```

- **对照**　[原版](https://github.com/mengxiangsama/middleware-component-lab/blob/b366c4b5128ceebf7ea06e1db4aa2cddffa1f6ff/labs/python-carrier-create-unknown/verify_delivery.py)加发一份正常回执后，三次拿到的都是序号 1，待确认 1、待投递 1。新脚本第一次未绑定，第二次按原策略处理，均不确认。
- **恢复**　第三次用 SQLite 触发器中止隔离写入。第四次在提交后、消息确认前强停消费子进程。第五次重读相同字节，只留一条隔离记录。随后序号 2 首次到达，乙票只保留原主单，甲票的 `inbox_seq` 仍为空。第三票收到同引用不同主单，另记一条业务冲突。
- **继续暂停**　缺主单、重名字段、原票状态不符、同位置已存其他字节分别在独立实例验证，均未改写证据或确认消息。该固定流例程仍可能阻塞，需告警与人工处理。若能核对带代号的流和发布前原文，另见[坏回执隔离](#malformed-receipt)。已有不同字节是预置对照，未实测流重建。

2026-12-16（北京时间），macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4/WAL、NATS Server 2.15.3、nats-py 2.13.0。真实单节点消息服务、独立消费者进程与本地数据库联调。回执为合成数据，另回归原 HTTP、强停恢复与重投。未覆盖真实承运商、发布确认遗失后的补绑、跨主机、掉电、同名流重建、人工裁决与实际交运。

[NATS 消费者限制](https://docs.nats.io/nats-concepts/jetstream/consumers) · [nats-py 拉取示例](https://github.com/nats-io/nats.py/blob/v2.13.0/README.md) · [SQLite 事务](https://sqlite.org/lang_transaction.html) · [SQLite UPSERT](https://sqlite.org/lang_upsert.html) · [返回场景](../../docs/scenarios/carrier-create-unknown.md#wrong-ticket)

<a id="lost-puback"></a>

## 快递查单回执已经入流，但发布端没拿到 PubAck

**解决什么问题？** 甲票已有主单 A，复查时却返回另一张主单 B。JetStream 已经保存这份回执，发件方却没有拿到流序号。此时收件端只能看到未绑定消息。直接沿用本地旧主单 A 会漏掉冲突，按当前流尾补绑又可能把乙票的回执当作甲票的证据。

**建议怎么用？** 如果已用固定的 JetStream 文件流，且可以接受并发抢先时暂停这次发布，先在 SQLite 保存待发原文，限定本次发布能写入的位置。丢确认时只核对该位置。正常收到确认时仍可走[原发布绑定和收件流程](#receipt-redelivery)。若只有本地收件提交后的故障，直接用[收件箱恢复](#receipt-inbox)更简单。

### 怎样接到查单适配器

沿用 [`expected_reply` 预登记、绑定与逐条收件](verify_delivery.py)。每票只做一次额外复查，使用同一账号、固定流 `RECEIPTS` 和主题 `carrier.recheck`。[补绑代码与断言](verify_publication.py)从合成查单回执已可用时开始。

1. **发送前**，从 `stream_info` 读取当前末序号 L。调用 `remember` 把原票引用、独立发布编号、L 和将要发送的完整字节写入同一 SQLite 库，提交后才发送。同票同文沿用原记录，同票改文拒绝。实际接入先迁移 `publication` 表，保护原文并约定保留期。
2. **发布时**，携带 `Nats-Expected-Stream`、`Nats-Expected-Last-Sequence=L` 和 `X-Carrier-Publication`。本例使用普通顺序追加的单流。若期间其他消息先写入，原条件失效。不要刷新 L 后直接重发，也不要把条件失败当成已成功的凭据。
3. **结果未知时**，`recover_binding` 仅用 `get_msg(STREAM, seq=L+1)` 读原位置。核实序号、主题、三个头和完整字节后，`attach` 在 `BEGIN IMMEDIATE` 内复核发布记录、原票和位置占用情况。空位首次写入返回 `BOUND`，同一绑定返回 `REPLAY`。请求读不到原件或证据不符时返回 `HOLD`。网络或写库异常向上传递，保留原计划，恢复后按原号再查。
4. **交运前**，用 `ticket_status` 检查回执是否齐全、是否存在冲突，另行核实实际交运条件。尚未绑定的消息不确认。补绑后仍要等收件与关联提交，才可依据回执决定是否继续。同票换主单进入[冲突核查](#conflict-review)，正文指向其他票按[错票隔离](#wrong-ticket)处理，不据此更改绑定。

### 运行和核对

使用 Python 3.12+、SQLite 3.37+、NATS Server 2.15.3、nats-py 2.13.0。已装依赖时从仓库根运行下列命令。也可以用[临时目录安装命令](#receipt-tools)一次跑完相关回归。

```sh
python3 -B labs/python-carrier-create-unknown/verify_publication.py "$(command -v nats-server)"
```

2026-12-16（北京时间），macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4/WAL、nats-py 2.13.0、NATS Server 2.15.3。三个全新目录分别运行，关键输出相同。

```text
PASS PubAck unread: seq=1 UNBOUND, pending=1, other ticket at seq=2
PASS restart: retry rejected 10071, 2 messages; ABORT then BOUND + REPLAY at 1, still held
PASS delivery=2: A unchanged, one B conflict, REVIEW_REQUIRED; other FOUND, pending=0/0
PASS seq=3: bound to original request, wrong reference QUARANTINED, other still FOUND
PASS foreign-id: HOLD, no binding or receipt
PASS changed-body: HOLD, no binding or receipt
PASS removed: HOLD, no binding or receipt
```

- 发布时给出无人订阅的回复地址，故意不接收 PubAck。真实消费者拿到序号 1，因未绑定而不确认。乙票再写入序号 2。正常停止服务并从同一文件目录重启，旧条件重发被拒绝，流中仍只有两条。此处是丢确认的可控复现，未注入真实网络丢包。
- SQLite 触发器中止首次补绑，原票仍处于 `AWAITING_RECEIPT`。解除故障后并发调用两次，分别得到首次绑定和重放。到第 2 次投递收件后才发现 B 冲突，A 不变。输出中的两项积压归零仅对应前两票。随后第 3 票即使正文指向乙票也只隔离第 3 票。
- 末尾三个反例分别让其他编号发布相同正文、相同编号发布不同正文、删除原消息。三票都没有绑定或新增收件。反例保留待核查状态直至销毁隔离实例。若 `MaxAckPending=1`，未解决的消息仍可能挡住后续投递。

**边界**　全流末序号条件会让不同票竞争同一位置，适合写入竞争较低的固定流。需保证发布者可信、流未重建、记录不回退、原文和消息保留到核实结束。旧流程没有保存发布计划时不能事后推算。未验同名流重建、跨机切换、多次复查、发布前响应丢失、真实渠道或实际交运。

[JetStream 发布条件](https://github.com/nats-io/nats.docs/blob/master/nats-concepts/jetstream/headers.md) · [nats-py 2.13.0 读指定消息](https://github.com/nats-io/nats.py/blob/v2.13.0/nats/src/nats/js/manager.py) · [NATS 2.15.3 错误码](https://github.com/nats-io/nats-server/blob/v2.15.3/server/jetstream_errors_generated.go) · [SQLite 事务](https://sqlite.org/lang_transaction.html) · [返回业务场景](../../docs/scenarios/carrier-create-unknown.md#lost-puback)

<a id="stream-generation"></a>

## 同名回执流重建后，不能用相同位置当作旧票证据

**解决什么业务问题？** 快递核查结果发进 JetStream 后没收到 PubAck。原流被删除再建，仍叫同样名字，序号也从 1 开始。恢复时即使查到相同序号、请求标记和原文，也不能据此认定是原流的收件证据。

**建议怎么使用？** 运维允许时，给每次新建的物理流名和主题加新代号，不复用原地址；这是更简单的隔离方式，未在本文演练。如果部署要求同名重建，在建流时设置全新 `carrier.archive.generation`，正常进程重启不换代。保存发布计划时，SQLite 先持久化流名、应用代号、JetStream 服务器创建时间 `created`、主题、目标序号、原发布编号和原始字节；不事后把新代号补进旧计划。

- 恢复程序在读取确切位置**前后**取管理 API 的流信息，只在两次身份都等于原计划且原位置消息匹配时保存带代号的绑定。没有流或代号变化保持待核查；管理接口超时交给上层有限重试，不作成功处理。nats-py 2.13.0 的 `StreamInfo` 不暴露本例使用的 `created`，故示例从标准管理 API 读原始 JSON。
- 这是失败封闭的核验步骤，不是跨管理和数据接口事务，也不能任意复用已有代号、接受复制了身份元数据的灾备镜像，或在已有绑定但尚未写业务回执时只凭裸序号消费。消费端必须使用同一身份约束，生产切换最好排空旧流并按不同物理名和主题迁移。身份不可核实就保留旧票、不自动重发。
- 原[固定流确认丢失](#lost-puback)方案可以照用在已核实不会同名重建的部署；本节另外验证绑定判断，不替换现有的收件 Worker，也没把两套方案整合到实际承运服务。

Linux x86_64，安装 nats-py 2.13.0 与 [NATS Server 2.15.3](https://github.com/nats-io/nats-server/releases/tag/v2.15.3)：

```sh
python -m pip install nats-py==2.13.0
python3 -B labs/python-carrier-create-unknown/verify_generation.py "$(command -v nats-server)"
python3 -B labs/python-carrier-create-unknown/verify_publication.py "$(command -v nats-server)"
```

[恢复检查](generation.py) · [真实建流和重建对照](verify_generation.py)。2026-12-16，OpenAI 托管 Linux x86_64、CPython 3.12.16、SQLite 3.55.0、NATS Server 2.15.3 单节点文件流、nats-py 2.13.0：

- 原流无 PubAck，补绑一次，再核对返回原绑定。
- 同名流重建并回灌相同位置、编号、头部和正文，旧规则会认为匹配；新规则不绑。即使误复制旧业务代号，服务端创建时间不同仍拦截。首次读完流信息、读消息前发生重建也保持不绑。
- 未配置流代号时不保存可恢复计划。文件流和 SQLite 均随测试回收。
- 未验真实快递渠道、真实网络中断、集群或灾备原样恢复、生产权限、新代通知、已绑定后的消费裁决。

参考：[JetStream 管理 API](https://docs.nats.io/reference/reference-protocols/nats_api_reference)、[流配置文档](https://docs.nats.io/nats-concepts/jetstream/streams)、[服务端流实现 v2.15.3](https://github.com/nats-io/nats-server/blob/v2.15.3/server/stream.go)。

<a id="qualified-intake"></a>

## 回执已补绑但还没入库：消费也要核对物理流

**解决什么业务问题？** 旧快递单已绑定回执流序号 1，消费前迁移了流。新流也有序号 1，甚至重新收到同一原文。如果 Worker 只按序号或正文找单，可能用新流回执推进旧单。

**建议怎么使用？** 新建流时生成不复用的代号，写入物理流名、主题和原发布计划。发布及恢复期间仍保留[原位置和正文核验](#lost-puback)；已绑定后，消费用 JetStream 实际交付的物理流名和流序号匹配 SQLite 原绑定，并核对主题、发布编号、原字节和业务回执。匹配才能写本地收件箱，提交后才 ACK。不要拿正文里的流名或票号代替可信的订阅来源。

1. 管理端创建 `RECEIPTS_<代号>`，主题 `carrier.recheck.<代号>`，正常服务重启不改变；新建物理流必须换代，避免重用旧名和主题。各代分开订阅，待核查不能转成另一代的成功，不要重复下单。
2. [消费代码](intake_generation.py) 在 SQLite 的 `BEGIN IMMEDIATE` 内重读原绑定，写入带流身份的 inbox。按原票唯一和物理流/序号唯一约束重投。默认模式下，若是新地址、仍未绑定、正文不合格或回执冲突则不入箱、不确认；生产应记录待核查并停相应消费或转有界人工队列，不靠无限重试自动治愈。
3. 提交前失败无收件记录；提交后 ACK 丢失时，同一原流的重复交付只能查回历史收件并确认。上游允许严格保留同名地址时，[管理 API 前后读](#stream-generation)只能帮助恢复绑定，不能用它假设 ACK 与跨组件核验原子完成。优先不复用物理地址；本例没有覆盖灾备原样复制旧物理名、跨账号同名、运维权限或持久代号登记。投递元数据的可信性来自固定 JetStream 连接、账户和受管订阅。

依赖与[上一例](#stream-generation)相同。从仓库根运行：

```sh
python3 -B labs/python-carrier-create-unknown/verify_intake_generation.py "$(command -v nats-server)"
```

[回环联调](verify_intake_generation.py)：新、旧物理流都真实送出序号 1，原文和发布编号完全相同。新流未入箱，ACK 进度仍为 0；旧流先注入提交前失败，0 条收件；真实重投后已提交但故意不 ACK，再重投只保留 1 条且旧流 ACK 进度变为 1。2026-12-16，OpenAI 托管 Linux x86_64、CPython 3.12.16、SQLite 3.55.0、NATS Server 2.15.3、nats-py 2.13.0。验证到收件箱，不含承运商、正式运单落库、跨主灾备或权限接入。

参考：[JetStream consumer](https://docs.nats.io/nats-concepts/jetstream/consumers)、[拉取消费示例](https://github.com/nats-io/nats.py/blob/v2.13.0/README.md)、[nats-py 投递元数据和 ACK 实现](https://github.com/nats-io/nats.py/blob/v2.13.0/nats/src/nats/aio/msg.py)。

<a id="malformed-receipt"></a>

## 缺主单或 JSON 损坏，如何保留原件并继续收下一票？

**解决什么业务问题？** JetStream 已收到甲票查单的原文，但没法从中确认唯一主单。若 `MaxAckPending=1`，一直不确认会占住唯一名额。需要保存可复核的原件，让乙票继续收件，同时阻止甲票进入正常收件箱。

**建议怎么使用？** 两票相互独立，且能可靠保存并跟进待核查记录时，才打开 `isolate_malformed=True`。需要整批按序处理或没有人工承接时，保持[默认暂停](#qualified-intake)。已有固定流只处理完整错票的，见[按原绑定隔离错引用](#wrong-ticket)。没有可信原件时先查原单，不能按重试次数放行。

### 发布与接收

1. [发布侧](generation.py)在空的隔离库运行 `prepare_generation(db)`，再调用 [initialize_inbox(db)](intake_generation.py)。每张票预登记一次复查，用 `save_plan` 存实际发送的字节和发布编号，按 `recover_generation` 核实原位置。物理流名和主题均带不复用的代号，每次发布使用唯一编号，所有计划在发送前持久化，不能事后按当前流尾补建。管理端和订阅来源须可信。
2. [拉取端](verify_intake_generation.py)使用文件流、持久消费者、逐条确认。本例将 `ack_wait` 缩至 0.35 秒以便观察重投。生产应按处理时间设置，写库故障时退避并告警。取到消息后调用 `await receive(db, None, msg, isolate_malformed=True)`。传入 `None` 表示按投递流和序号反查原票，避免从损坏正文猜测。
3. [收件代码](intake_generation.py)在 `BEGIN IMMEDIATE` 中重查唯一归属、代号、主题、发布编号和完整字节。还要检查相同位置的其他发布计划。若另一票的主题、发布编号、原文都吻合，即使尚未绑定也要暂停。仅仅抢同一位置、发布编号不同的未绑定计划不阻塞已核实的票。核对失败直接暂停。核对通过后再分类，SQLite 的 `qualified_receipt` 按原票和流位置分别唯一，保存原文与第一次接收时间。正常和隔离记录互斥。新建库用 `qualified_inbox` 和 `qualified_quarantine` 两个只读视图，旧版同名收件表须另行迁移。
4. 事务提交后才调用 `ack_sync`。写入失败让错误上抛，保留原消息重投。提交后未确认时只认身份、原文及分类全部一致的记录。收到 `QUARANTINED` 或 `QUARANTINE_REPLAY` 仍须暂停原票，按原引用人工核查。可从隔离视图列出待查原件。正常入箱后还要按业务核对运单和交运状态。

| 收到的内容 | 处置 |
| --- | --- |
| 已确认成功且原票引用一致，但没有运单列表、列表为空或仅含子单与签回单类型 | 保存 `MISSING_PARENT`，不从子单推断主单 |
| 严格解析拒绝的原文，如 JSON 截断、键重复 | 保存 `UNREADABLE_JSON`，保留原始字节，不选取最后一个同名字段 |
| 正常回执且[分类校验](verify.py)通过 | 进入正常收件视图，相同内容可重放 |
| 业务失败、错引用、已有主单条目但号码为空、其他未覆盖结构或已存证据不一致 | 此例不确认，继续核查。需要核实流已换代时看[原流核对](#stream-generation) |

### 运行和验收

从仓库根执行。Python 3.12+、SQLite 3.37+、nats-py 2.13.0、[NATS Server 2.15.3](https://github.com/nats-io/nats-server/releases/tag/v2.15.3)，保持断言开启。macOS arm64 可直接运行[临时安装和回归命令](#receipt-tools)。已装依赖时执行下列命令。

```sh
python3 -B labs/python-carrier-create-unknown/verify_malformed.py "$(command -v nats-server)"
```

[联调脚本](verify_malformed.py)使用回环随机端口和临时 SQLite 文件。第一组先观察未绑定及默认暂停。第三次投递用触发器中止写入，第四次让收件子进程提交后直接退出，第五次投递重读原件。在清理前，脚本核对两票的 `ref`、序号和分类。甲票为 `parcel-a / 1 / MISSING_PARENT`，乙票为 `parcel-b / 2 / INBOX`。其后独立流验证两个线程处理同一投递、仅含子单、截断 JSON、同位置不同发布编号，以及八种拒绝确认情形。

2026-12-17（北京时间），macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4、nats-py 2.13.0、NATS Server 2.15.3 单节点文件流。关键输出如下。

```text
PASS unbound then default hold: ACK floor=0, outstanding=1, waiting=1
PASS review write aborted: no receipt, no quarantine, no ACK
PASS exit after commit: delivery=5, one unchanged MISSING_PARENT, ACK floor=1
PASS ACK floor=2, outstanding=0, waiting=0: A held, only B in inbox
PASS duplicate field: two writers, one review row, redelivery acknowledged
PASS empty list, child only and truncated JSON: raw bytes kept for review
PASS different publication IDs: only the winning position owner recorded
PASS identical second plan held even before the second binding
PASS eight holds: wrong ref, failure, blank number, two owners, new stream, body, ID, old evidence
PASS server stopped and temporary store removed
```

最后八个反例依次为错引用、业务失败、主单号空白、双重归属、新物理流、不同原文、不同发布编号和历史证据冲突。双重归属在第二票补绑前后各测一次。后三种在隔离库预置差异。两个写者使用同一真实投递和独立连接。未测跨机并发、网络丢包、掉电、同名灾备恢复或旧库迁移。承运输入为合成数据，未接真实渠道、人工裁决系统或交运接口。

[消费者与待确认上限](https://docs.nats.io/nats-concepts/jetstream/consumers) · [客户端确认实现](https://github.com/nats-io/nats.py/blob/v2.13.0/nats/src/nats/aio/msg.py) · [SQLite 写事务](https://www.sqlite.org/lang_transaction.html) · [JSON 键值对钩子](https://docs.python.org/3.13/library/json.html#json.load) · [返回业务场景](../../docs/scenarios/carrier-create-unknown.md#malformed-receipt)

<a id="saved-before-send"></a>

## 查单回执写进 SQLite，发送前进程被杀，如何接手？

**解决什么业务问题？** 快递复查已拿到回执。发送进程保存原文后退出，接手者不知道消息是否进了 JetStream。目标是按原票找回同一份回执，两人接手时至多写入原位置一次，只有收件事务提交后才确认消费。

**建议怎么使用？** 已有 JetStream、每票一次额外复查、写入竞争低且允许抢位失败后转核查时，采用[保存计划](generation.py)和[按原条件恢复](resume_publication.py)。若本机已经可靠收件，直接走[本地收件箱](#receipt-inbox)。已确认固定流收到消息，只缺绑定，可[只读原位置](#lost-puback)。写入繁忙时不同票频繁争同一流尾，需另行设计分流或有序发布。

### 接到哪里

1. **初始化。** 使用独立 SQLite 文件和单副本 JetStream 文件流。流代号由可信配置分配，每代用新的物理流名和唯一主题，例如 `RECEIPTS_<代号>` 与 `carrier.recheck.<代号>`，流元数据 `carrier.archive.generation` 与代号一致。保留流和原文直至核对结束。仅对空库调用一次 `initialize_outbox(db)` 和 `initialize_inbox(db)`。前者禁止直接修改已存计划的业务字段，发布编号唯一，同一流位置只能绑定一票。不同票仍可先登记同一预期位置。
2. **取得回执时。** 通过查单上下文确定原票，用独立发布编号、原始字节和读取的原流身份保存计划。读取流尾 L 后将预期位置 L+1 固定到 SQLite，提交成功再发。不要从回执内的引用猜原票。首次保存和发送之间可以退出，恢复时不要重建计划。若流信息不可用或原文尚未落库，先按原引用核查，无法保证恢复相同字节。
3. **首次发布和恢复时。** 使用同一 `resume`。确认流代号、创建时间和主题，且尚未绑定、当前流尾仍是 L 时，才发送保存的字节和编号。由服务端校验 `Nats-Expected-Stream` 与 `Nats-Expected-Last-Sequence`，普通查询到空位不能独占它。网络等待期间不占用 SQLite 写事务。
4. **收件时。** [收件模块](intake_generation.py)按实际投递的流和序号反查绑定，验证主题、编号与正文，SQLite 提交后才调用 `ack_sync`。未绑定不确认。已入箱但确认失败可重投，详见[按物理流收件](#qualified-intake)。确认只代表保存了证据，运单冲突仍需[独立核查](#conflict-review)。

下列代码放在实验目录的异步适配器里。`nc` 是已连接的 nats-py 客户端，`db` 为已初始化的库路径，`ref` 是可信原票，`stream`、`subject` 对应同一代。仅首次登记调用 `save_plan`，重启后用现存计划调用 `resume`。

```python
from generation import Archive, save_plan
from resume_publication import resume

archive = Archive(nc)
await save_plan(db, archive, ref, stream, subject, publication_id, original_bytes)
result = await resume(db, archive, ref)
print(result.send, result.binding)
```

| 观察结果 | 应怎么做 |
| --- | --- |
| `SENT`、`RACED`（错误 10071）或 `UNKNOWN`（超时） | 这三个值只说明发送过程。代码均回读原位置，不能从发送结果推断归属。成功发出的进程也可能晚于另一个进程绑定。 |
| `LOOKUP` | 已绑定或流尾已推进，只查 L+1。消息删除后即使当前消息数为零也不改用下一位置。 |
| `BOUND` 或 `REPLAY` | 核实原流身份、位置、主题、发布编号、完整字节后，在 SQLite 写事务里重新比对计划。分别表示首次绑定和已有同一绑定。仍需单独确认收件进度。 |
| `HOLD`、身份不明或其他异常 | 保留计划并暂停放行。暂时断线、绑定写入失败可退避后按原票有限重试。位置被抢、流重建、原件已清理或证据异常需人工核查。不能重排位置或另起运单。 |

### 运行与证据

macOS 或 Linux，Python 3.12+、SQLite 3.37+、nats-py 2.13.0 和 NATS Server 2.15.3，保持 Python 断言开启。可用[macOS arm64 临时安装及回归命令](#receipt-tools)。已有依赖时从仓库根执行以下命令。

```sh
python3 -B labs/python-carrier-create-unknown/verify_resume.py "$(command -v nats-server)"
```

2026-12-18 北京时间，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4、nats-py 2.13.0、NATS Server 2.15.3。[验证脚本](verify_resume.py)只启用本机回环随机端口和临时目录。退出码 0，以下输出应同时出现。

```text
PASS sender killed after SQLite commit: plan=1, messages=0, inbox=0
PASS restart: both workers read tail 0, SENT + RACED (10071), BOUND + REPLAY, one message
PASS one receipt committed, ACK floor 0 -> 1, repeat=LOOKUP/REPLAY
PASS seq 2 accepted, binding rolled back, lookup bound without seq 3, ACK floor=2
PASS plan update rejected, earlier ticket still read at seq 1 when tail=2
PASS no plan, other publisher, changed bytes, deleted message and recreated stream: HOLD
PASS NoAck: publisher timed out, read-back bound seq 1, repeat kept one, not yet in inbox
PASS two tickets wanted seq 1: one stored, loser held, no seq 2
PASS servers stopped and temporary store removed
```

- 子进程报告已提交，父进程确认流中零消息后对该子进程发 SIGKILL。正常停止并用原目录重启 NATS。两个独立进程先各自读到末序号 0，再放行真实发布请求。仅一条写入成功。收件前确认位置为 0，收件后为 1。
- 第二票写入序号 2 后，用 SQLite 触发器中止绑定。解除故障后只补绑，不产生序号 3。此时重查第一票仍能找到原位置。另一组让两票同时争第一位，胜者入箱，另一票保持未绑定。
- 单独的测试流设置 `NoAck`，使客户端实际等待发布确认超时。消息已入流，读回后可绑定，但尚未入箱。此开关只用于实验。另测相同正文不同编号、同编号不同字节、删除原件和复制代号的同名重建，全部暂停。
- 适用前提是发布者可信、计划不删除或替换、流不回退、物理名称和主题不复用。发布条件无法原子校验创建时间。若检查后同名重建，事后拒绝绑定也无法撤销已经发出的字节。未验证同代灾备克隆、掉电、真实网络丢包、多机、旧库迁移、真实承运接口和交运。

[发布条件](https://github.com/nats-io/nats.docs/blob/master/nats-concepts/jetstream/headers.md) · [流配置与 NoAck](https://github.com/nats-io/nats.docs/blob/master/nats-concepts/jetstream/streams.md) · [服务端校验](https://github.com/nats-io/nats-server/blob/v2.15.3/server/stream.go) · [客户端发布](https://github.com/nats-io/nats.py/blob/v2.13.0/nats/src/nats/js/client.py) · [SQLite 事务](https://www.sqlite.org/lang_transaction.html) · [返回快递场景](../../docs/scenarios/carrier-create-unknown.md#saved-before-send)
