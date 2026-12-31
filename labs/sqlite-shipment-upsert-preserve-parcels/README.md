# SQLite UPSERT：更新运单头，不要级联删掉已有包裹

## 这个组件在项目中解决什么问题

发货扫描回调只想把运单从“已接收”改成“已扫描”。但 `INSERT OR REPLACE` 遇到唯一冲突时会先删除冲突行；运单主键即便写回相同的值，旧头被删除时仍会触发包裹外键的 `ON DELETE CASCADE`。目标是更新状态和版本，保留原有两条包裹明细和总共 7 件商品。

仅允许更新已登记运单或需要区分同版冲突时，先看[回调事务](#callback)。下方 UPSERT 适用于允许创建新运单且已确认内部 ID 映射的写入。

## 怎么使用

1. 在每个使用 SQLite 的连接初始化时开启并核对 `PRAGMA foreign_keys = ON`。示例以 `tracking` 为唯一业务键，将包裹关联到运单头的内部主键；实际多承运商场景应按自己的唯一规则建键。
2. 回调只更新拥有的字段。对相同业务键用 `ON CONFLICT ... DO UPDATE` 原地更新，不改主键。用业务版本拒绝迟到的旧事件：

```sql
INSERT INTO shipment(id, tracking, rev, status) VALUES (?, ?, ?, ?)
ON CONFLICT(tracking) DO UPDATE
SET rev = excluded.rev, status = excluded.status
WHERE excluded.rev > shipment.rev;
```

3. 提交后从独立连接同时核对头的状态、包裹 ID 和件数。只看外键完整性或主键是否相同不够：级联删除后数据库仍可能没有孤立行。例程把同版本与更旧版本视为非更新，真实平台若允许同版本冲突，应另外校验并记录。

仓库根目录运行，需 Python 3 内含 sqlite3，SQLite 3.24.0+：

```sh
python3 -B labs/sqlite-shipment-upsert-preserve-parcels/verify.py
```

经 CPython 3.12.16 / SQLite 3.53.1 / Debian 13 x86_64 测试：两个真实文件库都由另一个连接核对。REPLACE 与 UPSERT 都能得到内部 ID 501、运单 `000021`、版本 2、已扫描，且外键检查均返回空；REPLACE 后包裹为 0、总数 0，UPSERT 后仍为 101/102、7 件；迟到版本 1 不改变结果。未验证其他数据库、真实承运方或生产连接池。

参考：[SQLite 冲突处理](https://sqlite.org/lang_conflict.html) · [SQLite UPSERT](https://sqlite.org/lang_upsert.html) · [SQLite 外键动作](https://sqlite.org/foreignkeys.html#fk_actions) · [SQLite 官方 UPSERT 测试](https://github.com/sqlite/sqlite/blob/master/test/upsert1.test)

<a id="callback"></a>
## 只更新已有运单，同版本却收到两种状态怎么办？

在[扫码回执](../../docs/scenarios/shipment-scan-admission.md#callback)完成来源与字段校验后，若上游提供单调递增的整数版本和完整状态快照，调用 [apply](verify_callback.py)。样例假设单一来源、单号不复用。不适用于必须逐步执行的增量动作。多承运商要将来源纳入所有唯一键与查询。

1. 建库时执行 [SCHEMA](verify.py) 和示例中的 REVIEW 建表语句。每个回调用独立连接，开启外键，用 [BEGIN IMMEDIATE](https://sqlite.org/lang_transaction.html) 在读版本前取得写权限。只更新状态和版本，避免删除父行。SQLite 同时只有一个写者，事务内不要调用外部服务。
2. 更高版本更新，同版同值返回 replay，更旧版本忽略。同版异值保留已提交状态，把双方状态写入 review，重复冲突只记一条。仅比较当前版，不追溯历史版本。核实权威状态后用更高版本修正，不能凭到达顺序判断真伪。
3. 未知单号返回 unknown，交由上游暂存、核对原单后重投。事务失败不确认消费，遇锁忙可限次退避后从头重试。提交回包丢失可重放同一快照。若已用 REPLACE 删掉明细，须从可靠底单恢复后核对件数，重放状态不能重建包裹。

2026-12-29，macOS 26.5 arm64、CPython 3.13.7、自带 SQLite 3.50.4，无额外依赖。在仓库根执行：

```sh
python3 -B labs/sqlite-shipment-upsert-preserve-parcels/verify.py
python3 -B labs/sqlite-shipment-upsert-preserve-parcels/verify_callback.py
```

第一条复现 REPLACE 后 0 件与 UPSERT 后 7 件，第二条从 accepted 版本 1 开始，两个线程同时提交相同回调，再两次送入冲突状态。独立连接复核，两次运行结果一致：

```text
concurrent: ['replay', 'updated'] late: stale missing: unknown
review: [('000021', 2, 'scanned', 'returned')]
after callbacks: ((501, '000021', 2, 'scanned'), [(101, 2), (102, 5)], 7, [])
```

仅实测本机文件库。未联调消息系统、承运商或人工纠正。锁忙见[后续验证](#callback-busy)。

<a id="callback-busy"></a>
## 扫码状态写入遇到锁冲突怎么办？

**解决什么业务问题？** 运单 000021 有两包共 7 件。扫描 v2 可能拿不到写锁，也可能已更新但提交失败。两种情况都要保留回调，避免误确认或覆盖后到的签收 v3。

**建议怎么使用？** 在消费者校验来源、单号及单调版本之后，对已登记运单调用 [deliver_snapshot](verify_callback.py)。沿用 [shipment 与 parcel](verify.py) 和上节 review 表。若没有可靠重投通道，先持久保存输入。

- 每次独立连接，锁等待参数为 50 毫秒。先用 `BEGIN IMMEDIATE` 再比较版本。长读事务在 DELETE 日志模式下可阻塞提交。Python 连接上下文提交失败会尝试回滚，外层关闭连接后才退避。只对精确的 `SQLITE_BUSY` 重试，两次间隔分别为 10 和 20 毫秒，最多尝试三次。这些参数用于复现，不能当作请求总时限。
- `updated`、`replay`、`stale` 分别表示已更新、同版相同、已有新版。按业务规则确认已处理的快照。同版异值查 review，未知运单先核对登记。三次耗尽或其他数据库异常向上抛出，保留原消息，排查锁持有者或修复表结构后重投。提交回包丢失仍按原版本重送。
- 2026-12-30，macOS 26.5 arm64，CPython 3.13.7 自带 SQLite 3.50.4，无需安装依赖。在仓库根运行下列命令，另跑上节两条命令回归。

```sh
python3 -B labs/sqlite-shipment-upsert-preserve-parcels/verify_busy.py
```

[测试](verify_busy.py)用两个真实连接持锁与写入，在退避回调中控制解锁或插入新版，未测实际睡眠时长。两轮输出一致，末尾空列表表示无外键违规。最后在临时库移除表，验证非锁错误直接返回。

```text
writer busy: 3 attempts exhausted, still accepted v1
commit busy: rolled back to v1, retry updated v2, replay
late retry: stale, retained ((501, '000021', 3, 'delivered'), [(101, 2), (102, 5)], 7, [])
schema error: no retry
```

仅验本机文件库，未验 WAL、消息确认、跨机重投或承运商接口。参考 [SQLite 事务与提交失败](https://www.sqlite.org/lang_transaction.html)和 [Python sqlite3 连接上下文](https://docs.python.org/3.13/library/sqlite3.html#how-to-use-the-connection-context-manager)。

<a id="callback-redelivery"></a>
## 运单状态已写入但没确认，重投后怎么处理？

**解决什么业务问题？** 第一次投递时写锁一直被占用，第二次数据库已提交但消费者没有发 ACK。要求最终可查扫描状态、包裹不变，且消费者没有待确认消息。

**建议怎么使用？** 已有 JetStream 时，在[拉取消费循环](verify_jetstream.py)中将校验过的运单号、版本和完整状态交给 [deliver_snapshot](verify_callback.py)。用工作线程执行阻塞事务，返回后才调用 `ack_sync`。本例为单个持久消费者，文件流、显式确认、`AckWait=1s`、`MaxAckPending=1`，用于复现超时，实际等待时间须覆盖正常处理和本地重试。

1. 锁忙三次耗尽，保留未确认消息，原单仍是 accepted v1。解锁后等待服务端超时重投。
2. 同一流序号再次送达，更新到 scanned v2 并提交。故意跳过确认，再次拉取。若确认结果未知，也要允许重复投递。
3. 重读同版同值返回 replay，此时确认。只有已更新、同版同值或可信旧版可以走这条确认路径。未知运单与同版异值在示例中抛错，须核对登记或复核记录。长期故障需另设重投上限、告警和持久隔离，避免占满未确认额度。

在独立 Python 环境准备 [NATS Server 2.11.8](https://github.com/nats-io/nats-server/releases/tag/v2.11.8)，将可执行文件放在该环境 PATH 中。从仓库根运行，末尾参数也可换成可执行文件路径。脚本启动独立服务，只监听回环随机端口，退出后清理临时库与流。

```sh
python3 -m pip install nats-py==2.13.1
python3 -B labs/sqlite-shipment-upsert-preserve-parcels/verify_jetstream.py nats-server
```

2026-12-30，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4、NATS Server 2.11.8、nats-py 2.13.1。两次独立运行关键输出相同。

```text
busy: accepted v1, ack_pending=1
delivery 2: scanned v2, ack_pending=1
delivery 3: replay, parcels=2 units=7 pending=0 ack_pending=0 stream=1
```

消费者积压和待确认数均归零，流仍保存一条消息。测试使用真实超时重投，主动省略 ACK，未杀进程、未模拟网络分区，未联调承运商、发布端事务或隔离流程。参考 [消费者配置](https://docs.nats.io/nats-concepts/jetstream/consumers)、[客户端确认实现](https://github.com/nats-io/nats.py/blob/v2.13.1/nats/src/nats/aio/msg.py)。

<a id="callback-handoff"></a>
## 未登记运单先隔离，补登记后如何恢复？

**解决什么业务问题？** 前一票无底单，占满 JetStream 唯一待确认额度。目标是保留这票的可信全量快照，让下一票先签收，再由操作员核实并恢复前一票。

**建议怎么使用？** 沿用[上一节](#callback-redelivery)的服务端、Python 依赖和单消费者配置。将 [consume 和 handle](verify_handoff.py) 接在来源及字段校验之后。每个流生命周期独占一个数据库，流重建须换库或另加不可复用的流代次。流序号只识别同一次发布的重投，发布端换序号重发要另做业务去重。

1. 在同一个写事务内查隔离记录并调用 [apply_locked](verify_callback.py)。未登记则保存序号和原文，提交后才确认。此时 ACK 表示责任已转给本地待办。库忙时本例让服务端超时重投。长期不可写仍会阻塞，需要报警和恢复存储。
2. 若隔离提交后漏发 ACK，再次收到同序号同原文只确认接管，哪怕此时已有底单也不自动放行。隔离序号对应不同原文时拒绝。生产需限制原文访问与保留期。
3. 用 `SELECT seq FROM held WHERE resolution IS NULL` 查未结项。核对原件、补登记后由授权人员调用 `handle(db, seq)`。仍未知就保留待办，已更新、同版相同或过期则在同一事务写结论。重复操作返回原结论。同版异值仍需复核，示例不自动裁决。

在仓库根运行，临时文件库由脚本创建并清理。

```sh
python3 -B labs/sqlite-shipment-upsert-preserve-parcels/verify_handoff.py nats-server
```

2026-12-30，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4、NATS Server 2.11.8、nats-py 2.13.1。两次真实联调输出一致。

```text
store busy: held=0 pending=1 ack_pending=1
handoff replay: 000022 held, 000021 delivered, ack_pending=0
manual retry twice: 000022 scanned v2, resolved=1, units=7
```

第一行验证库忙时未确认。第二行验证故意省略 ACK 后真实重投，000022 仍是已登记的 v1，000021 已签收。第三行验证恢复两次只留一条已结记录，原两包共 7 件。另验隔离序号异文拒绝。未验证人工授权、跨流迁移、多人操作或集群切换。参考 [JetStream 待确认额度与重投](https://docs.nats.io/nats-concepts/jetstream/consumers)及 [SQLite 事务](https://www.sqlite.org/lang_transaction.html)。

<a id="callback-conflict"></a>
## 同版异值回调如何让后续运单继续签收？

**解决什么业务问题？** 000021 已签收 v3，又收到已扫码 v3。消费者只有一个待确认名额，如何保留争议且让 000022 继续处理？

**建议怎么使用？** 允许不同运单独立处理时，复用[隔离表及单流约束](#callback-handoff)。仅接收来源和字段已校验的全量快照。无需继续处理后续单时，可直接暂停核查，省去本地待办管理。

1. 拉取后调用 [consume](verify_handoff.py)。handle 用 BEGIN IMMEDIATE 串行检查。在同一事务中，[apply_locked](verify_callback.py) 按单号、版本和双方状态去重复核记录，handle 按流序号保存原文。任一写失败均不确认，修复后等重投。
2. 提交后才 ACK。漏确认重投命中同序号同原文时只确认接管。换序号重发可能另建待办。流重建必须隔离数据库。
3. 在本地测试库用下列查询分别核对冲突、未结项和当前状态。人工调用 handle(db, seq) 仍返回 review 时不结项。向权威来源核实后通过更高版本更正，再核对旧待办。不要靠重发异值覆盖签收。需监控未结项积压并限制原文访问。

~~~sql
SELECT tracking, rev, stored, received FROM review;
SELECT seq FROM held WHERE resolution IS NULL;
SELECT tracking, rev, status FROM shipment ORDER BY tracking;
~~~

准备 [NATS Server 2.11.8](https://github.com/nats-io/nats-server/releases/tag/v2.11.8) 放入独立环境 PATH，从仓库根运行。脚本在临时库内断言后清理，只监听回环随机端口。

~~~sh
python3 -m pip install nats-py==2.13.1
python3 -B labs/sqlite-shipment-upsert-preserve-parcels/verify_handoff.py nats-server
~~~

2026-12-31，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4、NATS Server 2.11.8、nats-py 2.13.1，两次末尾输出一致。

~~~text
hold failed: review=0 pending=1 ack_pending=1
conflict x3: review=1 open=1 both delivered v3 units=7 ack_pending=0
~~~

第一次用触发器拒绝隔离写入，复核表也回滚。第二次提交后故意省略 ACK，第三次确认后下一票完成。原两包 7 件不变，冲突待办仍开放。未模拟磁盘损坏、真实承运商、集群故障或人工审批。参考 [SQLite 事务](https://www.sqlite.org/lang_transaction.html)和 [JetStream 消费者](https://docs.nats.io/nats-concepts/jetstream/consumers)。
