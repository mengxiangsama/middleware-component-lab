# Valkey Streams 与 SQLite 处理库存预留重投

## 解决什么业务问题？

仓库有 7 件红色商品，收到预留 2 件的请求。消费者提交后还没确认消息就退出了。接手的人需要知道应扣一次还是只补确认。如果另一个消息用同一预留号要求 3 件，仓库还要能找回原请求，查清谁改了数量。

## 建议怎么使用？

已有异步预留队列、单个库存写库能承受串行写入时，把每条有效请求的业务结果和扣减放在同一个 SQLite 事务里。消费者组负责交接消息，库存库决定是否已预留。已有能把扣减和回执一起提交的库存库时可沿用，需针对该库重验事务与锁行为。只有结果或冲突记录已提交，才尝试确认这一条消息。

若下单接口必须同步返回订单和预留，优先看[同库条件扣减与建单](../../docs/scenarios/checkout-stock-reservation.md)。本例只处理**已经入队**的单 SKU 请求，不负责订单创建、付款、取消或到期归还。商品页接收的是库存绝对值时，另看[展示快照防乱序](../../docs/scenarios/stock-display-out-of-order.md)。

<a id="worker-recovery"></a>

## 运行与核对

从仓库根目录执行。需要 Python 3.11+（带 SQLite）、POSIX 系统和 Valkey 8.1.12。默认入口使用 curl、tar、GNU Make 和 C 编译工具下载并校验官方源码，在临时目录构建。已有该版二进制可以直接传入，任选其一。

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

接管验证限单机、未裁剪的单条待领消息。慢消费者与接管者重叠写入用同进程两个 SQLite 连接控制先后，强停用真实子进程。实际循环要沿用返回游标，回到 `0-0` 后再安排下一遍。若返回已删除的消息 ID，需用上游原单和回执对账，不能推断已处理。空闲阈值按真实耗时选择。未验证 Valkey 重启与复制切换、流裁剪补偿、跨机多库、历史迁移、外部副作用或生产吞吐。

[Valkey XAUTOCLAIM](https://valkey.io/commands/xautoclaim/) · [XPENDING](https://valkey.io/commands/xpending/) · [XACK](https://valkey.io/commands/xack/) · [8.1.12 官方组测试](https://github.com/valkey-io/valkey/blob/8.1.12/tests/unit/type/stream-cgroups.tcl) · [Stream 实现](https://github.com/valkey-io/valkey/blob/8.1.12/src/t_stream.c) · [SQLite 事务](https://www.sqlite.org/lang_transaction.html) · [隔离性](https://www.sqlite.org/isolation.html)
