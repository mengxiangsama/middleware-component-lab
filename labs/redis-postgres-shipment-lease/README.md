# Redis Streams + PostgreSQL：接管发货任务后再确认

**解决什么业务问题？** 发货 Worker A 等锁期间租约过期，B 接管后遇到锁超时或回执写入失败。旧代不能抢写，当前投递也不能提前确认。另一个窗口是 B 已把结果写入数据库，但在 Redis ACK 前退出，C 应复用已有回执，只确认当前消息。

**建议怎么使用？** Redis Streams 只唤醒和交接消息，PostgreSQL 保存任务代数、租期和唯一业务回执。用消息里的稳定任务 ID 去数据库申请这条任务。仅数据库确认完成且唯一回执已提交后，才使用 Redis 当前消费者及该次投递次数 ACK。

## 接到哪一步

[SHIP-43 真实争锁与提交恢复](#stream-db-lock)使用数据库当前时间。下方 SHIP-42 保留指定时间以验证精确到期边界。

1. 业务库先存在任务，流消息携带该任务 ID。首次 XREADGROUP 或 XAUTOCLAIM 后记录实际消息 ID、消费者标识和这一次投递次数。生产给每次进程启动独立的消费者标识，不用 `JUSTID` 代替带内容及次数的接管。
2. 用消息 ID 对应的**业务任务 ID**定位 PostgreSQL 记录。Redis 接管可能早于数据库租期到期，此时新消费者拿不到数据库代数，不执行业务、不 ACK。后续须重试这个待确认项或由 DB 扫描恢复；不能只读 `>` 等新消息。
3. 在同一事务内按任务 ID 和代数核对资格、更新任务并插入唯一回执。旧代更新零行。SHIP-42 使用指定时间。实际回写用 [SHIP-43 的锁后重验](#stream-db-lock)，仍须让两个写入一起提交。
4. 提交后用自动提交连接独立查询任务与对应代数的回执，再执行[原 Redis 归属检查脚本](../redis-stream-owner-ack-guard/ack.lua)。原 ACK 丢失时，新接管者看见匹配的已提交回执就只 ACK，不重跑业务。找不到回执不能用 Redis 有消息或 SQL 状态文字代替完成。
5. 两个组件没有跨库原子提交；恢复依赖稳定任务 ID、数据库可见结果与待确认项仍在。流消息被删除、裁剪或丢失时，需要数据库补扫/可靠投递，当前实验未覆盖。数据库读到的已完成回执在这一流程中不可再删除或变更代数。

## 运行与核对

macOS arm64 或 Linux x86_64，非 root，C 编译器、make、Python 3（含 pip）、curl、tar（含 xz 支持）、unzip。脚本校验 Redis 官方源码和 Zonky 打包的 PostgreSQL 二进制发行包，独立构建 Redis、安装 psycopg，启动两个只监听回环的测试进程，退出清理实例及依赖产物。无需 Docker 或线上账号。默认从头构建。复跑可用四个环境变量 `LAB_REDIS_SERVER`、`LAB_REDIS_CLI`、`LAB_PG_ROOT`、`LAB_PSYCOPG_DIR` 指向已校验的同版二进制与驱动目录，脚本仍会启动新的隔离实例。

```sh
sh labs/redis-postgres-shipment-lease/verify.sh
```

| 受控输入 | 真实 Redis 与 PostgreSQL 的结果 |
| --- | --- |
| Redis 已把消息从 A 交给 B，但数据库时间距租期还差 1 秒 | B 拿不到新代数，业务不写、ACK=0，Pending owner 仍是 B、次数 2。数据库到期边界才从代数 1→2。 |
| A 迟到报 99 件，并尝试 ACK | 旧代更新 0，旧投递 ACK=0，无数据库回执。 |
| B 写 12 件后注入提交前回滚 | 独立连接看不到回执，也不 ACK；回滚后 Redis 待确认项仍在。 |
| B 真正提交 12 件，但实验刻意不发送 ACK | C 领取第 3 次投递；数据库无新代数可领，读到已提交回执后 ACK=1。旧 B 和重复 ACK 均为 0，两个不同消息 ID 的同任务最终仍只留一条回执。 |

2026-12-08：OpenAI 托管 Linux x86_64 / CPython 3.12.16 / PostgreSQL 17.8 + psycopg 3.3.2 / Redis 7.4.12。[脚本源码](run_lab.py)用真实单节点进程和独立连接。用可控业务时间与零空闲阈值验证交错，不把它当线上超时配置；提交后不 ACK 是确定性故障注入，不是进程掉电、网络断开、持久化重启或主从切换。无真实运单、跨库 XA 或生产投递保证。

[Redis XAUTOCLAIM](https://redis.io/docs/latest/commands/xautoclaim/) · [Redis XACK](https://redis.io/docs/latest/commands/xack/) · [PostgreSQL UPDATE 条件复查](https://www.postgresql.org/docs/17/transaction-iso.html#XACT-READ-COMMITTED) · [返回场景](../../docs/scenarios/shipment-task-lease-recovery.md)。

<a id="stream-db-lock"></a>

## PostgreSQL 回写等锁，Redis 待确认项该怎么处理？

**建议**　先查库内回执是否已经提交。找不到已提交的同代回执，就保留消息。即使 Redis 已把消息交给 B，A 的业务租约仍可能有效。反过来，B 已提交 DONE 和同代回执时，C 只需要用自己这次投递的身份确认。没有 Redis、能接受轮询的项目，优先看[单库租约](../postgres-shipment-lease-claim/README.md)。

### 接入和失败恢复

1. 消费入口从消息取原任务号，保存消息 ID、当前消费者和实际投递次数。用 [claim_current](run_lab.py) 在空闲自动提交连接上只领这条任务。按语句开始时间筛到期任务，用 `FOR UPDATE SKIP LOCKED` 跳过忙行，再增加代数并用数据库时钟写租期。没领到时先查已提交结果。仍在运行或暂时锁住就留待复查，不改领队列里另一条任务。
2. 交回结果时，在 `with conn.transaction()` 内调用 `write_current`。它复用 [finish_in_transaction](../postgres-shipment-lease-claim/lock_wait.py) 先锁行，再单独比较代数、运行状态与 `lease_until > clock_timestamp()`。命中后在同一事务插入以任务号为主键的回执。函数返回成功时事务可能仍未提交，此时不能 ACK。这里不用会自行提交的单库 `complete`。
3. 返回 `False` 时先核对任务状态。已过期或已换代就停止旧代回写。锁超时 `55P03` 后先确认已回滚，预算内可用原票据有限重试，仍须重验租期。约束失败 `23514` 需先修正内容。提交结果未知先查库。若是承运商接单结果不明，另走[原引用查单](../../docs/scenarios/carrier-create-unknown.md)，不能因本地回滚就再叫一次快递。
4. 提交后由 `ack_after_db` 在独立自动提交连接查询 DONE 和同代回执，再由 [Lua 脚本](../redis-stream-owner-ack-guard/ack.lua) 在 Redis 内核对当前消费者与投递次数，匹配才 XACK。迟到的 ACK 返回 0。提交后漏 ACK 时，新接管者读到已完成结果就跳过业务写入。依赖任务 ID 不复用、完成结果不反转，消费组未重建且待确认项仍在。

### 2026-12-14 真实组合验证

macOS 26.5 arm64、Apple clang 21.0.0、GNU Make 3.81、CPython 3.13.7、psycopg 3.3.2、Redis 7.4.12、PostgreSQL 17.8 READ COMMITTED。使用上面的运行命令，脚本启动两个独立回环进程，自动断言后退出。核对退出码 0 和以下输出。原 SHIP-42 的三个固定时间用例也在 Mac 复跑通过。

```text
PASS expiry while blocked: RUNNING/1, receipts=0, pending=b/2, ACK=0
PASS locked target skipped: pending=b/2, unrelated job untouched
PASS 55P03: rollback to IDLE, RUNNING/2, receipts=0, pending=b/2, ACK=0
PASS 23514: DONE rolled back with receipt, pending=b/2, ACK=0
PASS SHIP-43 retry: DONE/2, one receipt of 12 units, ACK b=0 c=1 replay=0, pending=0
```

- SHIP-43 从 READY/0 开始。A 获得第 1 代，B 接管消息时尚未到期。用 `pg_blocking_pids` 观测 A 回写在租期内和到期后都被同一连接阻塞。解锁后拒绝 A 的 99 件。随后锁住目标行，B 跳过它，更高优先级的无关任务保持 READY/0。
- B 领到第 2 代。先触发 150 ms 行锁超时，再用 0 件触发 CHECK 失败。每次都独立检查任务仍在运行、无回执、待确认项归 B。改为 12 件后，提交前只有写连接可见，提交后独立连接可见。故意省略 B 的 ACK，由 C 接管第 3 次投递。最终只有第 2 代的 12 件回执，旧 B、当前 C、重复 C 的确认结果依次为 0、1、0。
- 1.5 秒首轮租期和零空闲接管阈值只为复现实验。没有模拟真实掉电、持久化恢复、集群切换或承运商交运。两个系统间没有原子提交，示例不保证外部操作只执行一次。

[Redis XPENDING](https://redis.io/docs/latest/commands/xpending/) · [Redis 7.4.12 消费组用例](https://github.com/redis/redis/blob/7.4.12/tests/unit/type/stream-cgroups.tcl) · [PostgreSQL 行锁](https://www.postgresql.org/docs/17/sql-select.html#SQL-FOR-UPDATE-SHARE) · [时间函数](https://www.postgresql.org/docs/17/functions-datetime.html#FUNCTIONS-DATETIME-CURRENT) · [锁超时](https://www.postgresql.org/docs/17/runtime-config-client.html#GUC-LOCK-TIMEOUT) · [事务上下文](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)
