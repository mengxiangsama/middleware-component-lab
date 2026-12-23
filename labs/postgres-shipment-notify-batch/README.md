# PostgreSQL：发货通知合并时按待办表补齐，不按通知条数处理

## 这个组件在项目中解决什么问题

仓库一次提交三票待发货，同一事务里三次发出相同的 `shipment_ready_batch / wake` 通知。PostgreSQL 会把这类重复通知合并。若工作者收到一次就只处理一票，剩下两票不会自动变成新通知。另一个工作者短暂锁住某票时，「本次没抢到」也不能认为队列已清空。

遇到历史待办重新入队、本库已存在回执或整批反复报主键冲突时，先看[逐票核对与差异恢复](#postgres-batch-review)。

## 怎么使用

1. 业务和待办同事务入库；用 `SELECT pg_notify('shipment_ready_batch','wake')` 作为加速信号，不把它当持久消息。相同 channel 与 payload 在同一事务可能合并。即使改成逐票 ID，监听断线也不会补发历史通知。
2. 工作者用独立连接先完成 `LISTEN shipment_ready_batch` 并提交注册，再扫描未完成待办。收到通知、启动或重新连接、定时补扫，都走同样的领取入口。
3. [SQL](drain.sql)按主键顺序限制批量大小，用 `FOR UPDATE SKIP LOCKED` 跳过正被处理的记录，在同一语句更新待办并写**本库**回执。每次唤醒处理多个短批，控制单批大小和每次处理上限；即使某次结果为空也定时补扫，不删未确认记录。若要向真实承运商发送，另持久化尝试号、结果与重试策略，不能把外部副作用塞进此示例的已完成标记。
4. 已用 PostgreSQL 时适合低延迟唤醒加定期补扫。已有 MySQL 而不需要 PostgreSQL 通知，可直接使用[持久 Outbox 与轮询](../../docs/scenarios/shipment-outbox-event.md)，不为通知跨库；独立服务要可靠回放时选持久消息或 CDC。

## 运行与证据

普通用户、Python 3 与 pip、curl、unzip、tar/xz。脚本校验 Zonky 的 PostgreSQL 发行包并启动临时回环实例，Psycopg 3.3.2 只安装到临时目录。macOS arm64 用 17.12，Linux x86_64 保持 17.8。默认从 Maven Central 和 PyPI 下载。

```sh
sh labs/postgres-shipment-notify-batch/verify.sh
```

已有本机包时可将 `PG_LAB_JAR` 指向 `embedded-postgres-binaries-darwin-arm64v8-17.12.0.jar`（macOS arm64）或 `embedded-postgres-binaries-linux-amd64-17.8.0.jar`（Linux x86_64）。仍会校验 SHA-256。离线时还需设置 `PIP_NO_INDEX=1` 和 `PIP_FIND_LINKS`，指向已预取[依赖及对应平台 wheel](../postgres-shipment-check-not-valid/requirements.txt)的目录。

原通知实验在 Debian 13.7 x86_64 / CPython 3.12.16 / PostgreSQL 17.8 / psycopg 3.3.2 两次运行：

- 提交前，另一个连接看不到待办且收不到通知；一次提交三票只收到一个 `wake`。错误按一次通知处理一票，留 102、103；同次唤醒继续扫后两票都有回执。
- 104 被另一个事务锁住时跳过它并提交 105，后续领取查空却仍有待办 104。释放后没有新通知，定时补扫路径补上 104。
- 五个原运单各一条、本库回执件数为 2、3、1、4、5，重复扫不加行。未连接真实消息、承运商、生产多机或规模测试。

[运行断言](verify.py) · [PostgreSQL NOTIFY](https://www.postgresql.org/docs/17/sql-notify.html) · [锁子句](https://www.postgresql.org/docs/17/sql-select.html#SQL-FOR-UPDATE-SHARE) · [官方异步通知测试](https://github.com/postgres/postgres/blob/REL_17_8/src/test/regress/sql/async.sql)。

<a id="postgres-batch-review"></a>
## 第一票已有回执，为什么后面的正常单也一直卡住？

**解决什么业务问题？** 切换消费端或导入历史待办后，201 要记 2 件，但同号回执已经记了 9 件。202 已有一致的 3 件，203 的 4 件还没登记。原批次语句在第一处主键冲突时整批回滚，反复叫醒工作者也补不上 203。仅忽略主键冲突又会让 201 看起来已经正确完成。

**建议怎么使用？** 如果业务明确允许各票独立处理，且本库可能已有回执，先锁住有限批待办，只补缺失回执，再按票核对。相符才完成，差异保留两边的原值等待核查。必须整批一起生效时仍应整体拒绝，不能跳过争议票。原[单语句版本](drain.sql)适合已保证每个未完成 ID 都没有回执的简单路径。

### 接入条件与流程

这里一个 ID 永久对应一票，不跨店复用，件数为正整数且是需要比对的全部业务内容。回执只允许增加。实际还分店铺、承运商、包装版本时，唯一键、行锁、比较和核准条件都应纳入对应字段。此例只登记本库事实，不能据此重发外部请求。

1. 按[原表结构](verify.py)准备待办表、回执表和主键。在停掉旧消费者、检查存量正件数后，一次性执行 [receipts.py](receipts.py) 中的 `MIGRATION`。它给待办增加两份差异值和批准参考号，并建立仅包含可领取记录的索引。演示的 ALTER 和建索引会影响在线写入，未验大表迁移。不能继续并用旧 SQL，它会重新选中待核查的票。
2. 每个工作者使用独立、空闲且 `autocommit=True` 的 Psycopg 连接。启动、重连、收到通知或定时补扫都调 `process(conn, limit)`，每次 1 至 100 票，另限每轮次数。监听连接单独保留。工作者按 ID 加行锁，跳过已锁待办。没有可领取记录仍可能有忙票或待核查记录。
3. 在同一 READ COMMITTED 事务内按序执行 `INSERT ... ON CONFLICT (id) DO NOTHING`，再用**下一条语句**按本批 ID 读取全部回执并加共享锁。等待竞争者提交后，后续语句可看到它的回执。查不到任一回执就回滚整批。比对一致时区分新增与重放，差异只写入待核查字段。事务提交成功后才向调用者返回结果。
4. 行锁跳过仅适用于领取阶段，唯一键和回执仍可能等待。连接应配置超时，示例每条语句上限 4 秒。死锁、锁超时等临时错误回滚后有限退避重试。提交结果未知先查原 ID 的状态和回执，再补扫。持续读不到回执先排查触发器和写入路径，避免无限重试。
5. **只有独立底单确认原回执正确**，且服务端已核准这项修正时，调用 `accept_receipt(conn, ticket, queued, posted, approval)`。锁住原票重读当前件数、两份差异值和旧回执，匹配后只修正待办并保留原差异与批准号。相同批准重试返回原结果，换批准号或读到变化则拒绝。如果回执本身错误，保留待核查状态，另走冲正流程。

这段接在工作者入口。导入模块前把实验目录加入项目模块路径。`conn` 为上述工作连接，移植到服务时由连接池提供。每次唤醒最多领取四个短批。

```python
from receipts import process

for _ in range(4):
    outcomes = process(conn, 20)
    if not outcomes:
        break
    print(outcomes)
```

### 如何核对

在仓库根执行上面的[运行脚本](verify.sh)，先跑原五票回归，再跑[批量补扫与并发复核](verify_receipts.py)。退出码应为 0，末尾多出以下五行。

```text
BATCH legacy=23505x2 unfinished=3 missing=203
BATCH rollback=clean 201=REVIEW(2/9) 202=REPLAY(3) 203=NEW(4) rescan=empty
BATCH stale=refused 201=CORRECTED+REPLAY retry=REPLAY audit=2/9/case-201
BATCH writerCommit=204:REVIEW(5/8) parallel=205:NEW(6) writerRollback=206:NEW(7)
BATCH missing=rollback repaired=207:NEW(10) receipts=7 unresolved=204
```

示例结束会关闭实例并移除临时目录。接到测试库后，可以在同一套表上执行以下只读核对。重点是区分仍待自动处理、已隔离和完成情况。

```sql
SELECT q.id, q.parcels, r.parcels AS recorded, q.review_queued, q.review_posted, q.approval_ref,
       CASE WHEN q.done_at IS NOT NULL THEN 'DONE'
            WHEN q.review_queued IS NOT NULL THEN 'REVIEW' ELSE 'READY' END AS state
FROM shipment_pending q LEFT JOIN shipment_local_receipt r ON r.id = q.id
WHERE q.id BETWEEN 201 AND 207 ORDER BY q.id;
```

- 201 在更正前为 2 对 9。核准后为 9 对 9，保留 2、9 和 `case-201`。两个连接同时确认，只有一个执行修正。202 复用原记录，203 新增 4 件。故意让最后一票更新失败时，前面的完成标记、隔离标记和新回执一起回滚。
- 204 等待另一事务，期间第二个工作者完成 205。对方提交 8 件后，204 的 5 件仍待核查。206 等到对方回滚后登记自己的 7 件。207 被测试触发器拦掉插入，整批回滚，解除后重试成功。最终 7 份本地回执、6 票完成、1 票待核查，没有待自动处理的票。

2026-12-23 在 macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.12、Psycopg 3.3.2 上用预取依赖连续三次核对。合成数据，本机回环实例，五个真实连接。并发用 `pg_blocking_pids` 确认等待。未对接审批系统、承运商、跨库或生产调度。批准号只是测试输入，值被改动后又改回的历史无法靠当前值识别，需另有不可回退的版本与审计。

参考 [并发快照](https://www.postgresql.org/docs/17/transaction-iso.html)、[回执插入](https://www.postgresql.org/docs/17/sql-insert.html)、[领取](https://www.postgresql.org/docs/17/sql-select.html)、[行锁](https://www.postgresql.org/docs/17/explicit-locking.html)、[通知合并](https://www.postgresql.org/docs/17/sql-notify.html)、[官方队列测试](https://raw.githubusercontent.com/postgres/postgres/REL_17_12/src/test/isolation/specs/skip-locked.spec)、[事务示例](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)。
