# Redis Streams + PostgreSQL：接管发货任务后再确认

**解决什么业务问题？** 发货 Worker A 等锁期间租约过期，B 接管后遇到锁超时或回执写入失败。旧代不能抢写，当前投递也不能提前确认。另一个窗口是 B 已把结果写入数据库，但在 Redis ACK 前退出，C 应复用已有回执，只确认当前消息。

**建议怎么使用？** Redis Streams 只唤醒和交接消息，PostgreSQL 保存任务代数、租期和唯一业务回执。用消息里的稳定任务 ID 去数据库申请这条任务。仅数据库确认完成且唯一回执已提交后，才使用 Redis 当前消费者及该次投递次数 ACK。

## 接到哪一步

[SHIP-43 真实争锁与提交恢复](#stream-db-lock)使用数据库当前时间。下方 SHIP-42 保留指定时间以验证精确到期边界。进程在提交前后被强停时，见[消费者退出与接手](#worker-exit)。写入端等不到回包时，见[提交请求与响应断流对照](#commit-link)。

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

<a id="worker-exit"></a>

## 发货 Worker 被强停，库里到底有没有记过这批货？

**解决什么业务问题？** 发货任务由 Redis Streams 投递，Worker 已执行写回执的 SQL，却在消息确认前退出。接手者可能看到同一条待确认消息，也可能收到另一个消息 ID 指向原任务。直接重跑会重复登记，先 ACK 又可能漏掉未提交的回执。

**建议怎么使用？** 用原任务号查 PostgreSQL 主库中同一代的 DONE 和唯一回执。已提交且件数相符时只确认当前投递。未查到时检查能否领取原任务，仍在租期内就留待复查。仅在数据库重新授予租约后，才执行允许重试的本地登记。没有 Redis 时可直接用[单库租约](../postgres-shipment-lease-claim/README.md)。外部下单结果未知要[按原引用查承运商](../../docs/scenarios/carrier-create-unknown.md)。

### 接入顺序

1. **消费者入口**　[Stream.read 和 Stream.reclaim](run_lab.py) 从消息取得稳定的业务任务号。保留消息 ID、消费者和投递次数。用新的消费者标识接手，不能把 Redis 的投递次数当作 PostgreSQL 的任务代数。此实验每次只留一个待接管项，空闲阈值 0 仅用于控制顺序。实际处理积压要[继续遍历接管游标](../../docs/scenarios/shipment-task-lease-recovery.md#claim-cursor)。
2. **恢复入口**　[recover](worker_exit.py) 接收两个空闲的自动提交连接、消息客户端、当前投递和可信业务清单中的预期件数。先用读连接查 `durable_receipt`。它同时核对任务号、DONE 和回执代数。一时读不到不能推断上次失败。用写连接的 [claim_current](run_lab.py) 仅尝试领取这一条，跳过忙行。领到后在一个事务中执行 `write_current`，先[锁行再重验代数和租期](../postgres-shipment-lease-claim/lock_wait.py)，完成任务与插入回执一起提交。
3. **确认入口**　提交后仍从读连接重新核对。回执缺失返回 `pending`，保留待确认项并退避。件数不同返回 `conflict`，停止自动处理并核查清单。命中时 `written` 表示本次写入，`reused` 表示复用已提交结果。只有[归属校验 Lua](../redis-stream-owner-ack-guard/ack.lua)返回 1 才说明本次确认生效。返回 0 时重新核实归属或已确认状态，不能覆盖新消费者。
4. **重试边界**　数据库不可用或提交结果未知时，不发送 ACK。恢复连接后重新从原任务号查起。确认结果未知也可核对待确认项和数据库。要求已完成的任务和回执不可随意删除或修改，预期件数不能从待核对的回执自身取得。若 Redis 数据已经丢失，还需另行补扫。

### 运行与验收

在仓库根使用非 root 账号。依赖与[原启动脚本](verify.sh)一致，需 C 编译器、make、curl、tar（含 xz）、unzip、Python 3 和 pip。脚本校验 Redis 源码和 PostgreSQL 发行包，安装隔离的 psycopg，启动两个回环实例。新增选项先运行原 SHIP-42 和 SHIP-43，再启动四个独立 Python 子进程。默认命令保留原有行为。

```sh
sh labs/redis-postgres-shipment-lease/verify.sh --worker-exit
```

**2026-12-15 实测**　macOS 26.5 arm64、Apple clang 21.0.0、GNU Make 3.81、CPython 3.13.7、psycopg 3.3.2、Redis 7.4.12、PostgreSQL 17.8 READ COMMITTED。每组初始状态为 READY/0，预期 12 件。核对退出码 0、一个正常 Worker 的 `exit=0`、三个指定 Worker 的 `exit=-9` 和以下输出。PID、端口每次不同。

```text
PASS control: worker returned COMMIT, ACK=1, exit=0, pending=0
PASS before COMMIT: killed, RUNNING/1, receipt absent, early ACK=0; expired -> DONE/2, ACK=1
PASS unread COMMIT: killed, DONE/1 visible, wrong units ACK=0, reused both rows, ACK=1
PASS returned COMMIT: killed, DONE/1 visible, wrong units ACK=0, reused both rows, ACK=1
PASS recovery: stale and repeated ACK=0, 3 duplicate events reused, 4 receipts/48 units, pending=0
```

| 断点与证据 | 接手结果 |
| --- | --- |
| SHIP-44 正常对照，COMMIT 返回后放行 | Worker 自行 ACK 一次，正常退出，待确认项为空。 |
| SHIP-45 写连接能读到 DONE 和回执，独立连接仍见 RUNNING/1，后端处于事务中 | 强停后会话消失，库中无回执。Redis 已接管，3 秒业务租期未到时不写、不确认。数据库时钟到期后领第 2 代，登记 12 件再确认。 |
| SHIP-46 用 libpq 发出 COMMIT 并排空发送缓冲，Worker 不取结果。父进程见后端已空闲，另一连接可见 DONE/1 和回执 | 强停后先用错误的预期 99 件核对，确认 0。改回 12 件，复用第 1 代并确认。 |
| SHIP-47 正常 COMMIT 已返回，尚未发 ACK | 同样保留第一代，无须等待租期或重新登记。 |

[进程控制及断言](worker_exit.py)用管道确认断点、进程和数据库会话，再对本次创建的子进程发送 SIGKILL。每次均检查原会话消失、原消息仍待确认、旧投递不能确认、接手者成功后再次确认返回 0。再按同一任务号发送不同消息 ID，比较任务和回执的 `xmin`，确认测试过程中两行未被改写。最后四个任务各一条回执，共 48 件，消费组待确认数为 0。行版本仅作本次测试观察，业务判断使用任务号与代数。

**限制**　未读结果的测试只改变客户端读取时机，未修改 PostgreSQL 持久化设置。独立连接已确认服务端提交完成，不能据此推断任意断线都已提交。未注入链路丢包，未在数据库执行 COMMIT 的中途杀数据库，也未验证 Redis 持久化、整机断电、主从切换、多条积压或真实交运。示例中件数来自合成清单。Redis 和 PostgreSQL 之间没有分布式原子提交。

[PostgreSQL 连接终止](https://www.postgresql.org/docs/17/protocol-flow.html) · [libpq 异步发命令与取结果](https://www.postgresql.org/docs/17/libpq-async.html) · [后端状态](https://www.postgresql.org/docs/17/monitoring-stats.html) · [psycopg 的 send_query](https://www.psycopg.org/psycopg3/docs/api/pq.html) · [psycopg 3.3.2 用例](https://github.com/psycopg/psycopg/blob/3.3.2/tests/pq/test_pgconn.py) · [Redis XAUTOCLAIM](https://redis.io/docs/latest/commands/xautoclaim/) · [XPENDING](https://redis.io/docs/latest/commands/xpending/) · [Redis 7.4.12 消费组用例](https://github.com/redis/redis/blob/7.4.12/tests/unit/type/stream-cgroups.tcl) · [返回发货场景](../../docs/scenarios/shipment-task-lease-recovery.md#worker-exit)

<a id="commit-link"></a>

## 发货提交后等不到回包，接管时能直接补写吗？

**解决什么业务问题？** 同样是写入端等不到 COMMIT 结果，请求可能没到 PostgreSQL，也可能只有回包没回来。直接补写可能重复登记，直接确认 Redis 消息可能漏记。

**建议怎么使用？** 写入端超时后丢弃原连接，保留消息。在消费者接管分支调用 [recover](worker_exit.py)，用独立连接按原任务号读主库。查到 DONE、同代回执且与可信清单件数相符，才用[当前归属和投递次数](../redis-stream-owner-ack-guard/ack.lua)确认。记录冲突或主库不可读时保留消息并核查。只有原租约已过期、成功领取新代数后才允许补写。外部交运结果未知时另按[业务引用查单](../../docs/scenarios/carrier-create-unknown.md)。

### 运行与核对

沿用上方非 root 构建环境，从仓库根运行。新选项额外下载并校验 [Toxiproxy 2.13.0](https://github.com/Shopify/toxiproxy/releases/tag/v2.13.0)，也可用 `LAB_TOXIPROXY_SERVER` 指向同版官方可执行文件。代理只用于测试，管理端和数据端均绑定独立回环端口。默认例和强停例无需代理。

```sh
sh labs/redis-postgres-shipment-lease/verify.sh --commit-link
```

[启动脚本](verify.sh)先跑 SHIP-42、SHIP-43。[断流用例](commit_link.py)只代理写入端，先确认空事务能收到 COMMIT，再用 [claim_current 和 write_current](run_lab.py)领取 READY/0 任务并暂写 12 件。写入端已读到回执、独立连接还读不到时，单向启用 `timeout=0`，直到销毁该代理。客户端发出 COMMIT 并刷出缓冲，读取可用输入后再等 250 毫秒，核对仍无结果。另一路连接通过后端 PID 查看状态，断开写入端并等待旧会话消失后再接管。

| 方向 | 独立连接观察 | 接手结果 |
| --- | --- | --- |
| SHIP-48 上行阻断 | 后端仍在事务中，最后一条语句不是 COMMIT。断开后暂写回滚，只剩 RUNNING/1 | 租约内不确认。等数据库时钟越过 5 秒租期，重领后写 DONE/2 和第 2 代回执 |
| SHIP-49 下行阻断 | 后端已空闲，最后一条是 COMMIT，独立连接读到 DONE/1 和第 1 代回执 | 99 件的错误清单无法确认，按原 12 件确认一次。任务与回执的 xmin 均未变 |

**2026-12-17 实测**　macOS 26.5 arm64、CPython 3.13.7、psycopg 3.3.2、PostgreSQL 17.8、Redis 7.4.12、Toxiproxy 2.13.0。复用本轮独立校验的发行包、驱动和编译出的 Redis，分别启动新实例。核对退出码 0 与末三行。两张回执只统计新增两单，XPENDING 检查整个消费组。

```text
PASS upstream: no COMMIT reply, no receipt, early ACK=0, expired -> DONE/2 ACK=1
PASS downstream: no COMMIT reply, DONE/1 visible, conflict ACK=0, reused ACK=1
PASS link: stale and repeated ACK=0, 2 receipts/24 units, pending=0
```

这里测的是回环 TCP 单向阻断与客户端限时等待。未测物理网络随机丢包、提交期间数据库崩溃、双库切主或真实交运。250 毫秒等待、5 秒租约与零空闲接管只用于构造交错。正式重试应限制频率，避免在主库不可读时连续抢占。

[Toxiproxy 超时实现](https://github.com/Shopify/toxiproxy/blob/v2.13.0/toxics/timeout.go) · [官方用例](https://github.com/Shopify/toxiproxy/blob/v2.13.0/toxics/timeout_test.go) · [libpq 异步结果](https://www.postgresql.org/docs/17/libpq-async.html) · [后端活动](https://www.postgresql.org/docs/17/monitoring-stats.html) · [Redis 接管](https://redis.io/docs/latest/commands/xautoclaim/) · [返回场景](../../docs/scenarios/shipment-task-lease-recovery.md#commit-link)
