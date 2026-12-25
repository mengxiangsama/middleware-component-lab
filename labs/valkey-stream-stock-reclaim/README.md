# Valkey Streams 与 SQLite 处理库存预留重投

## 解决什么业务问题？

仓库有 7 件红色商品，收到预留 2 件的请求。消费者提交后还没确认消息就退出了。接手的人需要知道应扣一次还是只补确认。如果另一个消息用同一预留号要求 3 件，仓库还要能找回原请求，查清谁改了数量。

## 建议怎么使用？

已有异步预留队列、单个库存写库能承受串行写入时，把每条有效请求的业务结果和扣减放在同一个 SQLite 事务里。消费者组负责交接消息，库存库决定是否已预留。已有能把扣减和回执一起提交的库存库时可沿用，需针对该库重验事务与锁行为。只有结果或冲突记录已提交，才尝试确认这一条消息。

若下单接口必须同步返回订单和预留，优先看[同库条件扣减与建单](../../docs/scenarios/checkout-stock-reservation.md)。若可能在领取前就裁掉消息，见[先受理再按回执补扫](#trim-reconciliation)。下方原接管实验只处理**已经入队**的单 SKU 请求，不负责订单创建、付款、取消或到期归还。商品页接收的是库存绝对值时，另看[展示快照防乱序](../../docs/scenarios/stock-display-out-of-order.md)。

<a id="worker-recovery"></a>

## 运行与核对

从仓库根目录执行。需要 Python 3.11+（带 SQLite）、POSIX 系统和 Valkey 8.1.12。默认入口使用 curl、tar、GNU Make 和 C 编译工具下载并校验官方源码，在临时目录构建。脚本直接进入 Valkey 源码的 `src/` 子目录，让同一个 Make 进程调度服务端和 CLI，避免从顶层并行递归构建时争写 `release.h`。已有该版二进制可以直接传入，任选其一。

```sh
sh labs/valkey-stream-stock-reclaim/verify.sh
# 已有本地二进制时
sh labs/valkey-stream-stock-reclaim/verify.sh /path/to/valkey-server /path/to/valkey-cli
```

[启动脚本](verify.sh)在 127.0.0.1 的临时端口分别启动测试实例并核对进程 ID，关闭持久化。SQLite 使用临时文件，独立连接核账。测试只强停自己启动并已报告事务位置的子进程。退出时移除测试实例、临时数据库和本次构建目录。

| 用例 | 预期业务状态和关键输出 |
| --- | --- |
| [原接管流程](verify.py) | A 提交后模拟中断。B 用 `>` 读不到旧消息，未达到空闲条件时无法接管。用 `XCLAIM IDLE` 在测试中设置空闲时间后，B 接管并确认。库存 7 → 5 → 5，`pending=0; stream=1` |
| [真实进程退出](verify_recovery.py) | 下面两条各用一个初始库存为 7 的 SKU。A 在事务中或提交后发信号并阻塞，父进程确认是该子进程后发 SIGKILL。B 等到实际空闲达到 120 毫秒再通过 `XAUTOCLAIM` 取得原消息，未改写空闲时间 |

```text
PASS SIGKILL before_commit: stock 7 -> 7 -> 5, receipts 0 -> 1, deliveries=2, pending=0
PASS SIGKILL after_commit: stock 7 -> 5 -> 5, receipts 1 -> 1, deliveries=2, pending=0
```

### 在消费者哪里接入

1. 在一个可信来源、一个库存库内让 `event_id` 唯一标识一次预留意图。换 Stream 消息 ID 重发也沿用同一业务号。新消息用 `XREADGROUP`，超时接管用 `XAUTOCLAIM`。两条路径都把返回的实际条目交给 [`ticket` 和 `handle`](reservation.py)。业务字段恰好为 `event_id`、`sku`、`units`，顺序任意。标识使用 1 至 80 个 ASCII 字母、数字或 `_.:-`，数量为无前导零的 1 至 9 位正整数。
2. 在新库执行一次 `initialize(path)`，再装入权威库存。事务用 `BEGIN IMMEDIATE` 取得写入资格。先查 `receipt`，同号同 SKU 同数量直接返回原结果。同号换内容在 `conflict` 留存新请求并保留原回执，不自动改量。这里按最先提交的有效请求裁决。若上游允许改量，需要[另带版本的修改协议](../../docs/scenarios/cart-hold-quantity.md)。
3. 首次申请执行 `UPDATE stock SET units=units-? WHERE sku=? AND units>=?`。扣到货写 `RESERVED`，已知 SKU 余量不足写 `SHORT`。缺货是本例约定的终态。以后补货也不会把旧拒绝改成成功，重新申请需要新的业务意图和编号。未知 SKU 不写缺货回执。
4. 提交之后复用[归属检查 Lua](../redis-stream-owner-ack-guard/ack.lua)，在同一个脚本内用精确消息 ID 核对 `XPENDING` 的消费者和投递次数，再执行 `XACK`。返回 0 时保留已提交的业务结果，由当前持有者重放核实。该脚本不阻止另一个进程写库。消费者实例名须唯一，正常接管不使用 `JUSTID`，不手工改投递次数或重建同名流和组。投递次数只用于当前待确认项的核对。
5. SQLite 写锁忙、事务失败或结果不明时不抢先确认。用原业务号限次退避或交给下一位接管者。冲突写入失败也要重试。未知 SKU 修复目录后可用原条目重试。格式错误的消息留在待确认列表，须告警、持久记录、人工核查再处置，不能无限快速重领。示例没有自动死信转移。

核账时按预留号查 `receipt(event_id, sku, units, result)` 和 `conflict(event_id, offered_sku, offered_units)`，通过 `stock` 查余量。再用 `XPENDING lab:stock:events reservation` 核对交付状态。测试退出后不保留数据，可直接查看[各阶段查询和断言](verify_recovery.py)。确认只移除该组的待确认项，Stream 正文仍在。

### 实测范围

**2026-12-18，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4、Valkey Server 和 CLI 8.1.12**，Apple clang 21.0.0 从官方源码构建。使用现有测试二进制和全新下载构建两种入口，均得到上述结果。另核对以下合成请求。

| 输入或故障 | 实测 |
| --- | --- |
| 换消息 ID 重发 r1，随后改数量或 SKU | 红蓝各剩 5 件。原回执不变，两种冲突各留一条。用触发器拒绝冲突入库时待确认仍为 1，修复后接管落账并确认 |
| 剩 5 件申请 6 件 | 返回 `SHORT`，仍剩 5 件 |
| 两个独立请求并发抢最后一件 | 两个写连接中一个成功，一个缺货，余量 0。补至 8 件后重投被拒的请求，仍为 8 件 |
| 旧消费者尚未提交就被接管 | 新持有者写库遇到 `SQLITE_BUSY`，独立读者仍见 7 件、没有回执。旧消费者随后提交，库存变成 5 件。旧消费者迟到确认、仅持有者不符、仅投递次数不符都返回 0。新持有者返回 1，7 件只扣到 5 件 |
| SKU 未建、负数量、重复数量字段 | 补建 SKU 后原条目接管成功。末尾两条坏消息未扣货，特意保留 `pending=2` 到测试实例退出 |

**2026-12-04 的历史证据**见[原示例](https://github.com/mengxiangsama/middleware-component-lab/commit/87a5db9c397200c55bc8f27c7318410e0a2098bd)。当时 Debian 13 x86_64、CPython 3.12.16、SQLite 3.53.1、Valkey 8.1.12 只验证合法且充足的一笔请求，模拟未确认。2026-12-18 在[修改前的函数](https://github.com/mengxiangsama/middleware-component-lab/blob/62a165f18703659f8c2f909c8f5eecac6b5c49af/labs/valkey-stream-stock-reclaim/verify.py)上单独做 SQLite 对照，同号改 3 件被视为重复，另一号从 5 件扣 6 件得到 −1。旧样例没有防超扣或冲突识别证据。现在每条申请显式带 SKU，旧消息和表结构不能直接混用。

接管验证限单机、未裁剪的单条待领消息。慢消费者与接管者重叠写入用同进程两个 SQLite 连接控制先后，强停用真实子进程。实际循环要沿用返回游标，回到 `0-0` 后再安排下一遍。若返回已删除的消息 ID，需用上游原单和回执对账，不能推断已处理。空闲阈值按真实耗时选择。原接管实验未覆盖 Valkey 重启与复制切换、流裁剪补偿、跨机多库、历史迁移、外部副作用或生产吞吐。

[Valkey XAUTOCLAIM](https://valkey.io/commands/xautoclaim/) · [XPENDING](https://valkey.io/commands/xpending/) · [XACK](https://valkey.io/commands/xack/) · [8.1.12 官方组测试](https://github.com/valkey-io/valkey/blob/8.1.12/tests/unit/type/stream-cgroups.tcl) · [Stream 实现](https://github.com/valkey-io/valkey/blob/8.1.12/src/t_stream.c) · [SQLite 事务](https://www.sqlite.org/lang_transaction.html) · [隔离性](https://www.sqlite.org/isolation.html)

<a id="trim-reconciliation"></a>

## 预留消息被裁掉，待处理已经是零，仓库为什么还有漏扣？

**解决什么业务问题？** 在 [异步库存预留](../../docs/scenarios/checkout-stock-reservation.md#trim-reconciliation)中，A 领了请求还没扣货，B 扣了货还没确认，C 甚至没读到。三条都被裁掉后，接管只能发现 A、B 的删除 ID。待处理列表清空时，C 仍然没人处理。如果还有一笔受理后没来得及发消息，流里更无从查起。

**建议怎么使用？** 如果库存服务能先保存每笔有效申请，用同一 SQLite 库留存预留号、SKU、数量，再发只带预留号的 Valkey 消息。消息让正常请求尽快处理。独立补扫从已受理却没有匹配回执的记录找缺口。两条路径共用库存事务，只有拿到 `RESERVED` 才表示成功，`accepted` 只表示申请已保存。

| 已有条件 | 选择与代价 |
| --- | --- |
| 建单必须同时确认库存，能放在同一关系库 | 用[同库下单与预留](../../docs/scenarios/checkout-stock-reservation.md)，无须等队列。 |
| 流中仍有完整业务字段，只处理消费者掉线 | 用[原消息接管](#worker-recovery)，减少受理写入。无法靠接管找回未读就被删除的申请。 |
| 容许异步结果，库存端可持久受理 | 用本节的申请表。代价是多一次本地写入、补扫、记录保留与对账。若允许等到扫描再处理，库存事务本身不依赖消息到达。 |
| 老系统已丢消息，既没有受理记录也没有可信原单 | 先从来源核查。流 ID 不能推出 SKU、件数或是否扣过，不要猜测补扣。 |

### 运行与验收

需要 Python 3.11+ 自带 SQLite、POSIX 系统和 Valkey 8.1.12。从仓库根执行下列命令。[启动脚本](verify.sh)用 curl、tar、GNU Make 和 C 编译器在临时目录构建校验过的源码，再依次执行旧例和[裁剪实测](verify_trim.py)。已有二进制可用[上文第二条命令](#worker-recovery)。

```sh
sh labs/valkey-stream-stock-reclaim/verify.sh
```

2026-12-18 在 macOS 26.5 arm64、Apple clang 21.0.0、CPython 3.13.7、SQLite 3.50.4、Valkey 8.1.12 回环单节点实测。四笔申请使用四个各有 7 件的商品，每笔要 2 件。仅测试流执行 `XTRIM ... MAXLEN = 0` 来制造故障，生产环境须独立规划保留期。

| 预留号 | 裁剪前 | 接管报告已删除 | 最终处理 |
| --- | --- | --- | --- |
| picked | 领到，未扣 | 是 | 补扫扣 2 件 |
| debited | 已扣，未确认 | 是 | 有回执，补扫跳过 |
| unread | 已入流，未领 | 否 | 补扫扣 2 件 |
| unsent | 受理提交后、XADD 前子进程被强停 | 否 | 补扫扣 2 件 |

```text
PASS SIGKILL after acceptance before XADD: intent visible, stream empty, retry replay
PASS trimmed=3 deleted IDs=2 unread ID absent, pending=0 yet unresolved=3
PASS sweep interrupted: first debit kept, second rolled back, two unresolved
PASS retry handled 2 then 0, four SKUs 7->5 each, late deliveries ACK=4, receipts=4
PASS concurrent scan and delivery: one debit, one receipt; sweep left pending=1, SHORT after restock kept 8
PASS unaccepted request and malformed wakeup pending=2; unmatched receipt rolled back
PASS SQLite 3.50.4: reopened 6 intents/6 receipts, removed test directory
```

前三条全部被裁掉，`XPENDING` 先显示 2。测试用 `XAUTOCLAIM` 从 `0-0` 扫描，最小空闲设为 0，返回空消息列表和两个已删除 ID。此后待处理为零，库存库还有 3 笔未结。按每页 2 条补扫，第二笔在扣减之后写回执时触发 SQLite 约束错误。另一连接看到第一笔已提交，第二笔扣减回滚。移除故障后从最早未结项重试，处理两笔，再扫为空。重投四笔，四个商品仍各余 5 件。最后两份回执分别来自抢最后一件与缺货重放对照。无申请的消息和带多余字段的消息留待核查，因此实验结束时仍有两条异常待办。

### 在库存服务里接入

1. 新库执行一次 [initialize_inbox](intents.py)，装入权威库存。使用单独的流 `lab:stock:intent-wakeups` 和组 `stock-decisions`，与旧版完整消息模式分开。受理入口先完成授权，调用 `accept`。预留号、SKU 和件数一旦受理就固定。同号同内容返回 `replay`，改量或换货拒绝，不能复用预留号表达新的意图。
2. 受理提交后才调用 `wake`。发送超时可按原号再唤醒，也可等补扫。正常消费者用 `XREADGROUP`，接管者用 `XAUTOCLAIM`。将取得的单条记录和当前消费者名交给 `consume`。消息不携带数量，按号回读数据库。只有事务成功后才用[确认脚本](../redis-stream-owner-ack-guard/ack.lua)核对持有者与投递次数。沿用上文的消费者唯一命名及接管约束。
3. 调度入口调用 `sweep(path, limit)`。每次只取一页，[排除待核货号](#held-skus)后按受理顺序查缺少匹配回执的申请。每笔独立提交，再次扫从最早的未结记录开始。**不要对不断缩小的未结集合累加 OFFSET。** 正常消费与补扫都在 `BEGIN IMMEDIATE` 后按号重读，复用 [decide](reservation.py) 条件扣减并保存回执。竞争时两条路径都可能返回同一个结果，统计请按回执计数。补扫没有投递凭证，不执行 XACK。
4. 写锁忙或提交结果不明时换连接读回执，限次退避后重试。某页中断后已提交的记录仍有效。缺失原单、内容冲突或坏消息要暂停对应处理并告警核查。不要把失败请求跳过后声称已清空积压。缺货 `SHORT` 是本例终态，补货后也不自动改成成功。

### 最小接线与核账

下面的 `cmd` 为[测试用回环客户端](verify.py)，返回解码后的命令结果。将此函数放入该实验目录，通过 `run_case` 传入新 SQLite 文件路径和专用实例。实际服务中应把受理、消费和补扫分开调度。

```python
import sqlite3
from contextlib import closing
from intents import GROUP, STREAM, accept, consume, initialize_inbox, sweep, wake


def demo(path, cmd):
    initialize_inbox(path)
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("INSERT INTO stock VALUES ('red', 7)")
        cmd("XGROUP", "CREATE", STREAM, GROUP, "0-0", "MKSTREAM")
        print(accept(path, "r1", "red", 2))
        wake(cmd, "r1")
        [(_, [entry])] = cmd("XREADGROUP", "GROUP", GROUP, "worker-1",
                             "COUNT", "1", "STREAMS", STREAM, ">")
        print(consume(cmd, path, "worker-1", entry))
        print(accept(path, "r2", "red", 1))  # 此处故意不发送第二条
        print(sweep(path, 10))
        print(db.execute("SELECT units FROM stock WHERE sku='red'").fetchone())
```

应先看到 `accepted` 和 `('RESERVED', 1)`，第二笔返回 `accepted`，补扫得到 `[('r2', 'RESERVED')]`，余量为 `(4,)`。下面的查询在库存库内按号核对，缺回执的结果列为 NULL。与 `XPENDING lab:stock:intent-wakeups stock-decisions` 分开看。

```sql
SELECT i.event_id, i.sku, i.units, r.result, s.units AS remaining
FROM intent i JOIN stock s ON s.sku = i.sku
LEFT JOIN receipt r ON r.event_id = i.event_id AND r.sku = i.sku AND r.units = i.units
ORDER BY i.seq;
```

### 已验证边界

测试使用独立连接核对提交结果。强停针对已写申请尚未发送的子进程。补扫与迟到消费在同一进程并发，只有一笔实际扣减。另验未知预留号不确认、非法字段不扣减、无匹配申请的回执触发约束后扣减回滚。命令行用例退出时删除临时库。未验证订单服务到库存受理之间的可靠交付、跨库原子性、多 SKU、取消或到期、数据库丢失、复制切换、持续调度和生产容量。申请及回执必须保留至不再可能有重试或迟到消息。

参考 [XTRIM](https://valkey.io/commands/xtrim/) · [XREADGROUP](https://valkey.io/commands/xreadgroup/) · [XAUTOCLAIM 的删除列表](https://valkey.io/commands/xautoclaim/) · [Valkey 8.1.12 实现](https://github.com/valkey-io/valkey/blob/8.1.12/src/t_stream.c) · [上游消费者组用例](https://github.com/valkey-io/valkey/blob/8.1.12/tests/unit/type/stream-cgroups.tcl) · [SQLite 事务](https://www.sqlite.org/lang_transaction.html) · [SQLite 隔离](https://www.sqlite.org/isolation.html)。

<a id="held-skus"></a>

## 首笔回执和原单不符，后面的商品一直漏扣怎么办？

**建议隔离余额可疑的 SKU，同时保留核账入口。** 在独立库存、可异步确认的单品预留中，直接取第一条未结就处理，会在同一条冲突上反复失败。若共用库存池，应按整个池暂停。参见[方案比较](../../docs/scenarios/checkout-stock-reservation.md#held-skus)。

1. 库存服务接入 [intents.py](intents.py)。SQLite 比对回执与原单，数量不符暂停该货号，货号不符暂停双方，缺原单暂停回执货号。`sweep` 在 LIMIT 之前排除这些货号，其他 SKU 继续处理。消息消费和补扫在写事务内再次检查，若选中后才出现冲突，当前调用仍报错，下次重新选页。
2. 从同一实验目录在库存库上调用 `held_skus(path)` 查看待核货号，调用 `unresolved(path, 100)` 看前 100 笔未结申请。两次读取可能跨提交，仅用于排查。补扫返回空不能解除告警。用下列 SQL 核对差异，另查原始审批与出入库流水。不要照抄测试中的故障注入或直接改余额。
3. 经授权修复后再用原号重试。补扫不确认消息，原消费者仍持有投递时可重读回执再确认。持有者已变则交接管者处理。每次裁决额外比对账表，适合小库。大表成本、同错的两份记录、整单联动与自动修复未验证。

```sql
SELECT r.event_id, i.sku, i.units, r.sku, r.units, r.result
FROM receipt r LEFT JOIN intent i ON i.event_id=r.event_id
WHERE i.event_id IS NULL OR r.sku<>i.sku OR r.units<>i.units;
```

用页首依赖从仓库根运行 [verify.sh](verify.sh)，查看 [mismatch 断言](verify_trim.py)。本次使用校验后从源码构建的二进制作为两个参数，默认命令也会按同一版本构建。

```sh
sh labs/valkey-stream-stock-reclaim/verify.sh
```

```text
PASS orphan: no open intents but red still held
PASS mismatch: green=6, held red/blue, pending=1; repaired red=4 blue=6 green=6 pending=0
```

2026-12-25，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4、Valkey 8.1.12 回环实例。三款各 7 件，首单红款扣 2 件后人为把回执改成蓝款。修复前页长 1 直接报错。修复后绿款未发消息仍扣 1 件，红蓝两款暂停，红款投递未确认。另验数量错配被拒。恢复已知原始回执后，补扫与红款迟到消费合计只扣一次，最终红 4、蓝 6、绿 6。最后单独删去首单模拟原单遗失，未结申请为空仍拦截红款。两次联调及原有强停、裁剪、竞争回归通过。
