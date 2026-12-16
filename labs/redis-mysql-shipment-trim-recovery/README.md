# Redis Streams 正文被裁剪，MySQL 待发货任务怎么补回来？

**解决什么问题？** 两条发货提醒都已投递未确认。101 还没执行；102 已经提交库内结果，但 ACK 没发出。Redis 裁掉正文后，待确认列表可能只剩 ID。接手方用 `XAUTOCLAIM` 清掉悬空引用，看到 pending 归零，也不能推断 101 已经处理。

**怎么用？** MySQL 保存任务、开始时间和真实结果，Redis 只负责唤醒。先提交任务，再投递携带稳定任务号的消息；调度端周期补扫数据库到期的 READY，按原任务号重新发提醒。消息可重复发，业务不能重复做。没有正文的 Redis ID 用于告警，不能当业务主键或直接标成功。

## 接入步骤

1. 用 [schema.sql](schema.sql) 创建真实状态表和本地结果表。写任务记录后才 `XADD ship:wake * task_id <原任务号>`，消费者共用发货组。Redis 7.4 读自己未确认的消息可能返回空正文，`XAUTOCLAIM` 的第三项是清理的消息 ID，并非接管到的消息。继续按返回游标扫到 `0-0`。消失 ID 不一定能反推出业务任务号；没有 ID 告警也不能排除漏发。
2. 在独立定时器中按 `status='READY' AND not_before <= UTC_TIMESTAMP(6)` 分批补扫。重复提醒仍使用原任务号，不动已完成、执行中或未来任务。正式系统需给扫描配速、分页和退避，避免积压一直重发第一页；执行超时要由[租约、代数和锁后时间重验](../mysql-shipment-lease-claim/README.md)另外处理，再将符合策略的任务恢复为可领。不要一见 Redis 空就把所有 RUNNING 改成 READY。
3. 消费端先按任务号核对状态。若副作用只是**同库写入**，可短事务锁行、写业务结果并置为完成；重复提醒读原结果，只在结果已落库后确认消息。例程共用[核对 owner 和投递次数的 ACK 脚本](../redis-stream-owner-ack-guard/ack.lua)。如调用真实承运商，不要把网络调用放进锁内；承运商结果不明时用[原引用查单](../../docs/scenarios/carrier-create-unknown.md)，而不是换业务号盲重发。
4. 监控 PEL 时同时看 MySQL 的到期未处理数量和最老等待时长。Redis 8.2 起可用 [ACKED 裁剪](../redis-stream-trim-acks/README.md)减少正文过早删掉，代价是慢消费组可能使长度达不到目标；它不能覆盖消息从未发送或整个 Stream 丢失。若系统尚无 Redis，允许轮询时优先考虑直接用 MySQL 领取。

## 运行并核对

```sh
sh labs/redis-mysql-shipment-trim-recovery/verify.sh
```

非 root，Python 3（保留断言）和 pip、curl、tar、make、C 编译器。Linux x86_64 还需 sha256sum、dpkg-deb，macOS arm64 需 shasum。脚本校验官方 Redis 7.4.12 源码并编译，按[Linux](../mysql-commission-settlement/mysql-env.sh)或 [Mac](../mysql-commission-settlement/mysql-macos-env.sh) 准备 MySQL 8.0.46 和 PyMySQL 1.1.2。两者仅监听回环，MySQL 使用 TLS，Redis 仅使用本次临时密码。**脚本里的清空式裁剪只用于合成故障，不能照抄到生产。**

| 阶段 | 实际结果 |
| --- | --- |
| 删除两条已投递正文 | `XPENDING` 仍是 2，重读两条都是空；`XAUTOCLAIM` 返回 2 个删除 ID，接管正文 0，之后 pending 变 0。库里 101 仍 READY，只有 102 有业务结果。 |
| 查库补扫两次 | 只为 101 和从未发提醒的 103 各补发两次，不动 102（已完成）、104（执行中）及 105（还没到期）。 |
| 消费四条提醒 | 两条生成结果、两条识别为重放；101/102/103 最终各一个本地结果，组内无待确认提醒。 |

2026-12-11 托管 Debian 13 Linux x86_64 / Python 3.12.16 / PyMySQL 1.1.2，用真实 Redis 7.4.12 和 MySQL 8.0.46 联调。[测试与扫库代码](verify_trim.py) · [XAUTOCLAIM 官方文档及示例](https://redis.io/docs/latest/commands/xautoclaim/) · [XREADGROUP 空正文例子](https://redis.io/docs/latest/commands/xreadgroup/#what-happens-when-a-pending-message-is-deleted) · [Redis 7.4.12 Streams 源码](https://github.com/redis/redis/blob/7.4.12/src/t_stream.c)。

**本次裁剪实验没有验证**承运商调用、真实扣库存、Redis 重启/主从/集群、多个扫描器长期公平、端到端只发一次、线上裁剪阈值或自动恢复过期租约。本例没有加第二套发货系统，只展示从同一个可信任务表补回唤醒。

<a id="restart-generation"></a>

## Redis 重建后，迟到确认不能确认新一轮提醒

**解决什么业务问题？** Redis 不保存 Stream 或消费组，重启后 MySQL 仍有未做任务。重建时，若沿用同一 Stream key，匹配同一消息 ID、消费者名和投递次数的旧 ACK 可能确认另一条新提醒。给已有消息的 Stream 用 `$` 建组，还会直接跳过组创建前的提醒。

**建议怎么使用？** 将 Redis 当提醒而非业务台账。MySQL 保留原任务号、状态及唯一业务回执。确认需要重建而不是原存储暂时不可达时，协调恢复者在持久库分配增量代数，把代数放进 **新 Stream key**。每个消费者把收到消息时的完整 Stream key 保存到 ACK 票据里，确认时不用当前配置替换它。已有完好的 Stream 不要只因断线就换代。

1. [示例](verify_restart.py)用 MySQL 一行、条件递增演示切代；部署时把重建入口与发布者、消费者协调起来，避免独立恢复者反复递增或旧发布者冒充新代。先创建新 Stream 的消费组，再发布；如果已写入要从头读的新代消息，用 `0-0` 创建组而不是 `$`。恢复时先检查组是否已存在，不盲目重置在用组的位置。
2. 从 MySQL 分批补扫已到期的 READY 行并发出原任务号，直到补齐。提醒允许重投，不把是否有 PEL、是否 ACK 当作业务完成。RUNNING 任务交给[租约接管](../mysql-shipment-lease-claim/README.md)，未来到期任务继续等待；数据库停机时不猜结果。
3. 消费时事务内锁任务，只有可执行状态才写本地业务结果和唯一回执。提交后再用原票据 ACK；已完成消息用原回执去重。旧 Stream/组不存在不代表任务成功，也不要把 ACK 重试转发到新 Stream。真实承运商调用仍需要业务幂等与查原单。

```sh
sh labs/redis-mysql-shipment-trim-recovery/verify.sh --restart
```

2026-12-12，托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、真实 MySQL 8.0.46（回环 TLS）与 Redis 7.4.12。在同一个临时 Redis 数据目录，禁用 AOF/RDB 后先正常停旧实例，再启动一个新进程；MySQL 服务不中断，另用新连接继续。实际结果：

| 对照 | 可核对结果 |
| --- | --- |
| 复用 Stream key | 测试显式复用 `1-0`、消费者和投递次数，旧 ACK 返回 1，103 从该组 pending 消失，但 MySQL 仍 READY |
| 新 Stream key + 保留原票据 | 新旧票据除 Stream key 外相同；旧 ACK 返回 0，新组的 2 个 pending 都还在 |
| 已有消息再建组 | `$` 组取不到先写入的 2 条，`0-0` 组都取到 |
| 从 MySQL 恢复 | 101、103 各落一次本地结果，101 与已提交 102 的重投只重放；结束时 3 笔结果，104/105 不提前执行 |

显式 ID 用于可重复演示碰撞，不表示普通 `XADD *` 重启后必然复号。示例验证的是丢失临时 Stream 后恢复，不等同于 Redis 持久化恢复、主从故障转移、在线双写切代、跨租期重新领取或真实发货；没有实现生产恢复协调器。旧 PEL 与新任务的身份隔离和 MySQL 的业务代数是两层机制。

官方依据：[XGROUP CREATE 起点](https://redis.io/docs/latest/commands/xgroup-create/)、[XACK](https://redis.io/docs/latest/commands/xack/)、[Redis 持久化](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)、[Redis 7.4.12 消费组上游例程](https://github.com/redis/redis/blob/7.4.12/tests/unit/type/stream-cgroups.tcl)、[InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

<a id="claim-cursor"></a>

## 接管返回空批，却还有到期的发货提醒

**解决什么问题？** 发货 Worker 停止后，接管扫描先碰到 10 条还不够空闲的待确认项，一条较旧的提醒排在后面。若看到空批就从头重扫，可能一直跳不到后面的到期提醒，MySQL 对应任务继续等。

**怎么使用？** 在已有 Redis Streams 消费组的接管 Worker 中，按每个 stream＋组保存本轮返回的游标。每次触发只扫描可接受的页数；即使当前批正文为空，游标不为 `0-0` 就继续，预算用尽则交给下一次触发。只有游标回到 `0-0` 才结束本趟；稍后必须从头再扫，因为此前没到空闲阈值的消息以后可能到期。新消息消费、到期接管和 MySQL 补扫分别调度，不能用其中一项的空结果代替另两项。

```
XAUTOCLAIM <stream> <group> <unique-consumer> <min-idle-ms> <cursor> COUNT <page-size>
# Redis 7.4.12 返回：[next_cursor, claimed_entries, deleted_ids]
# 先处理这一批正文，再沿 next_cursor 继续；达到页预算可留到下个节拍。
```

[Redis 官方 XAUTOCLAIM](https://redis.io/docs/latest/commands/xautoclaim/)说明，一次最多扫描 `COUNT × 10` 个待确认项，最多返回 `COUNT` 份正文，因而可能有下一页却没有本页正文；[7.4.12 消费组测试源码](https://github.com/redis/redis/blob/7.4.12/tests/unit/type/stream-cgroups.tcl)亦可对照。若返回 `deleted_ids`，是正文缺失，走[库内补扫](../../docs/scenarios/shipment-task-lease-recovery.md#trimmed-notification)而不是当业务完成；`XPENDING` 总数也不能区分是否满足空闲阈值。

**业务接入顺序：** Redis 提醒带原任务号 → MySQL 短事务判断到期和当前业务状态，首次写结果，已有结果只重放 → 仅提交或核对已提交后，以领取时的消费者和投递次数调用归属 ACK。接管只移动消息归属，不能证明原 Worker 停止，也不保证外部发货不重复；已有承运商调用必须分开用业务租约、独立幂等和原引用核对。取阈值时要考虑正常处理耗时，不能照搬测试的 60 秒。游标丢失可从头开始，但不是成功凭据；频繁重启若老扫不到后段，应监控游标是否前进，保留数据库补扫。没有 Redis 时，允许轮询延迟则优先评估[同库任务租约](../../docs/scenarios/shipment-task-lease-recovery.md)，不必为解决这个问题额外引入消息设施。

```sh
sh labs/redis-mysql-shipment-trim-recovery/verify.sh --claim-cursor
```

**2026-12-14 组合实测**（OpenAI 托管 Debian 13.7 x86_64、CPython 3.12.16/PyMySQL 1.1.2、Redis 7.4.12 与 MySQL 8.0.46 InnoDB TCP/TLS，独立回环）：[业务与游标断言](verify_cursor.py)。12 条未确认，前 10 条没到空闲阈值；第 11 条对应 111 尚未落库，第 12 条对应 112 已提交未 ACK。每趟只从 `0-0` 查第一批，连续两次都是空正文但返回 `11-0`，112 是唯一结果。每次仅查一页且延续游标后，111 新做一次，112 只重放，两个提醒归属 ACK 成功。下一趟前第 9 条变为可接管，109 新做一次；其余 9 条归属和投递次数不变，总计 3 个本地结果。测试用 `XCLAIM … IDLE … JUSTID` 设置空闲时间，不是线上等待、压测、Redis 故障转移、队列部署或真实承运商联调。

<a id="rdb-rollback"></a>

## 旧 RDB 同时带回已确认的发货提醒、丢掉新提醒

**解决什么业务问题？** 发货任务 101 在快照后提交并确认。任务 102 在快照后创建、投递并被领取。Redis 单独回退后，101 回到待确认列表，102 连正文都不在。只接管待确认项会漏掉 102，只按消息重新执行业务又会重复记录 101。

**建议怎么使用？** 已有 Redis Streams 消费组且 MySQL 台账完整时，先隔离旧发布者和消费者，核对任务库没有随快照倒退，再分别核对待确认项和库内积压。原组仍在，保留其位置。组和 Stream 都丢失时另用[换代重建](#restart-generation)。仅靠轮询即可满足时，直接用[同库租约](../../docs/scenarios/shipment-task-lease-recovery.md)。

### 运行与核对

在仓库根执行，无需常驻数据库。依赖见页首。脚本只使用临时回环实例，结束时清理。

```sh
sh labs/redis-mysql-shipment-trim-recovery/verify.sh --rdb
```

[恢复例程](verify_rdb.py)在 101 已领取时执行一次手动 `SAVE`，固定这份 `dump.rdb`。之后确认 101，发布并领取 102，再停止原实例。两次恢复都用同一份快照、新的 Redis 进程和数据目录，MySQL 始终在线。自动保存和 AOF 关闭。同步 `SAVE` 会阻塞服务，这里仅用于构造小型隔离样本。

| 核对时点 | Redis | MySQL |
| --- | --- | --- |
| 恢复前 | 101 已 ACK，待确认的是 102 | 101 有一条结果，102 为 READY |
| 读旧 RDB 后 | `XRANGE` 只有 101，`XPENDING` 恢复原消费者和次数，读取新消息为空 | 两个任务都保留 |
| 接管并确认 101 后 | 待确认数归零 | 102 仍到期未做 |
| 补扫两次再消费 | 102 获得两个不同消息 ID，分别确认 | 第一次 DONE，第二次 REPLAY，只有一件 |
| 再次读同一快照 | 101 再次接管，补扫不再投递 | 101 和 102 仍各一件，104 执行中、105 未到期均未改变 |

### 在项目哪里接入

1. **消费端**用唯一的实例名领取或接管。调用 `finish` 前从同一条消息取消息 ID 和任务号。它先核对本次消费者，再调用 [`apply_local`](verify_trim.py)。库内事务锁住任务行，写入唯一结果与 DONE，或核对已有结果。只有提交成功或已核实的重放才执行[原子归属 ACK](../redis-stream-owner-ack-guard/ack.lua)。中途换人时 ACK 返回 0，保留已提交结果，由当前消费者复核。提交结果未知先查库。
2. **核查异常**时，已完成任务的结果缺失或件数不符就回滚并停止确认，查明原因后按原任务号重试。例程把已知为 1 的测试回执改为 2，确认待处理项仍在，再恢复已知值。线上不能照此猜值修账。回执正常情况下须保持不可变。不能用可被 [Python 优化模式](https://docs.python.org/3.13/using/cmdline.html#cmdoption-O)移除的断言作业务校验。
3. **补扫端**始终按 [任务表](schema.sql) 的到期 READY 调用 `publish_ready`，独立于消费组进度。接管一页没有结果仍要看[下一游标](#claim-cursor)。本例只有一个待接管项，旧进程已停，空闲阈值设为 0。生产需设合理阈值、有限重试、补扫分页和退避。恢复的旧票据在接管前甚至能与快照完全相符，不能只靠投递次数隔离旧进程。

### 2026-12-15 本机联调证据

macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS、Redis 7.4.12。直接下载与预取依赖运行均通过，核对以下输出。独立数据库连接检查最终状态及逐任务件数。

```text
PASS before restore: 101 committed and ACKed, 102 delivered and pending
PASS old RDB: pending 101 returned, 102 missing; mismatched receipt kept 101 pending
PASS pending=0 but MySQL 102 READY; two scans yielded DONE then REPLAY
PASS second restore: 101 replayed, no republish, effects=101:1,102:1; 104/105 untouched
```

另用 `python3 -O` 在独立 MySQL 夹具中直接调用 `apply_local`，同一个 DONE 分别配缺失、两件、一件三种结果。原实现三次都返回 REPLAY，修复后前两次拒绝，最后一次返回 REPLAY。完整实验依赖测试断言，请正常运行。

只覆盖单机 RDB 恢复和合成本地结果。未测试 AOF、故障转移、双库共同回退、线上并发切换或承运商。真实下单结果未知需[按原引用查单](../../docs/scenarios/carrier-create-unknown.md)。

参考 [Redis 持久化](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)、[SAVE](https://redis.io/docs/latest/commands/save/)、[7.4.12 消费组持久化实现](https://github.com/redis/redis/blob/7.4.12/src/rdb.c)、[消费组示例](https://github.com/redis/redis/blob/7.4.12/tests/unit/type/stream-cgroups.tcl)和 [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

<a id="aof-pel-restart"></a>

## 用 AOF 重启后还有待确认项，按哪一个状态补发货？

**解决什么问题？** Redis 强停后用原 AOF 启动，队列恢复出两条待确认项。一笔早已在 MySQL 落库，另一笔还没做；还有一笔 MySQL 已到期但从未进 Redis。单看消费组待确认数，既可能重复执行，也可能漏掉第三笔。

**怎么用？** Redis 按部署策略配置 AOF；不要因为重启就清空消费组或随意从尾部建新组。库内结果仍以 MySQL 为准。先把旧 Worker 隔离，再按消费组的待确认记录接管，分别检查原任务号。已有一致回执只确认，不重做；待执行的事务成功后再确认。即使 PEL（消费组待确认列表）已空，独立补扫也必须找达到执行时间的 READY 任务。超时 RUNNING 仍用租约接手；真实承运商结果未知应按原引用查，不能直接重交。

```sh
sh labs/redis-mysql-shipment-trim-recovery/verify.sh --aof
```

**可核对的配置与结果**　实验仅停自己启动的 Redis；`appendonly yes`、`appendfsync always`，关闭周期性 RDB 保存及自动 AOF 重写，复用同一个 AOF 目录。2026-12-16 北京时间，OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、Redis 7.4.12 与 MySQL 8.0.46/InnoDB 回环 TLS。SIGKILL 重启后，已确认 101 不再 pending；102 落库未确认只重放，103 未完成才做，旧持有者 ACK 被拒；补扫找回从未进队列的 104。最终 101–104 各一条本地结果，运行中和未到期任务不动。MySQL 没有重启，未验证每秒刷盘、机器掉电、损坏 AOF、AOF 重写、主从切换、跨库同时回退或真实发货。若实际恢复的是[旧 RDB](#rdb-rollback)，待确认项也可能复活或遗失，不能按本实验推断全数保留。

[实测脚本](verify_aof.py) · [启动命令](verify.sh) · [隔离 Redis/本地结果核对](verify_trim.py) · [Redis 官方持久化](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)。

<a id="due-retry"></a>

## 缺发货资料的任务退避，不堵后续正常单

**解决什么业务问题？** 第一笔订单还没拿到可发货地址。若每次都重领这条最旧提醒，或者从待发列表先取一条再检查时间，后面的正常单被拖住。若把提醒提前确认但没记下重试时间，坏单以后可能再也不醒。

**建议怎么使用？** Redis Streams 只负责尽早唤醒；MySQL 保存业务任务、重试到期时间、尝试证据以及本地结果。失败后先提交重试时间或人工待核查，再确认本次唤醒。定时独立扫 MySQL 已到期的任务，确保没有消息也能恢复。无需低延迟时，可以只用 MySQL 补扫，减少运维面；不能只凭 Redis PEL 的空闲时长推断业务什么时候该重试。

1. Worker 收到提醒，按任务 ID 锁 MySQL 原记录。未到期、已完成或已经转人工时，读取原结果，不增加尝试次数；缺业务记录不可直接确认。例子同库地址标记为空时，把尝试次数、确定的失败原因和下次到期一并提交；到上限则保存转人工状态。仅为本地发货写入，不发承运请求。
2. **确认晚于提交。** 若本地事务回滚，提醒继续未确认；若提交后确认未到，新 Worker 读原到期时间，不重复尝试。用拥有者和交付次数核对原提醒再确认；订单、Redis 代号两层仍需保持各自约束。例子里的 `XCLAIM … 0` 只是确定性模拟接管，不是生产参数。
3. 定时查询 `WHERE run_state IN ('READY','RETRY') AND due_at <= ? ORDER BY due_at,task_id LIMIT ...`，**先筛到期，再限量**。多个 Worker 入事务后还要重新核对。索引按数据规模验证；落在线上以数据库时钟为准，例子用逻辑秒 0/59/60/119/120 做精确对照。此例固定 60 秒和最多 2 次只是演示，生产按失败类型、退避抖动和 SLA 配置；未知承运结果应[查原请求](../../docs/scenarios/carrier-create-unknown.md)，不能按失败随意重提。

Linux x86_64 非 root、Python 3、curl、make/C 编译器、dpkg-deb。复用本目录锁定的 Redis 7.4.12、MySQL 8.0.46 和 PyMySQL 1.1.2。支持已验证的独立发行包路径，见脚本。

```sh
sh labs/redis-mysql-shipment-trim-recovery/verify.sh --retry-due
```

[实现和业务断言](verify_retry_due.py)。2026-12-16，OpenAI 托管 Linux x86_64、CPython 3.12.16、Redis 7.4.12、MySQL 8.0.46/InnoDB TLS、PyMySQL 1.1.2。101 提交前中断不记尝试；提交重试时间后故意不 ACK，接管及重复提醒不增加次数，旧 Worker 无法确认被接管的交付。102 在 0 秒完成，101 到 60 秒才二试，随后转人工；103 未发过提醒，到 120 秒由补扫写入本地发货记录。最终 102/103 各 1 件、101 无发货且有 2 次失败原因、PEL 为 0。未测真实等待 60 秒、分库、周期调度、多 Worker 负载、真实地址或承运 API。
