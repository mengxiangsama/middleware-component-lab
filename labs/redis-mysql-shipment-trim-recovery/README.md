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

Linux x86_64 非 root，Python 3＋pip，curl、tar、sha256sum、dpkg-deb、make 和 C 编译器。脚本校验官方 Redis 7.4.12 源码并编译，借 [MySQL 8.0.46/PyMySQL 依赖清单](../mysql-commission-settlement/mysql-env.sh)启动数据库。两者仅监听回环，MySQL 使用 TLS，Redis 仅使用本次临时密码。**脚本里的清空式裁剪只用于合成故障，不能照抄到生产。**

| 阶段 | 实际结果 |
| --- | --- |
| 删除两条已投递正文 | `XPENDING` 仍是 2，重读两条都是空；`XAUTOCLAIM` 返回 2 个删除 ID，接管正文 0，之后 pending 变 0。库里 101 仍 READY，只有 102 有业务结果。 |
| 查库补扫两次 | 只为 101 和从未发提醒的 103 各补发两次，不动 102（已完成）、104（执行中）及 105（还没到期）。 |
| 消费四条提醒 | 两条生成结果、两条识别为重放；101/102/103 最终各一个本地结果，组内无待确认提醒。 |

2026-12-11 托管 Debian 13 Linux x86_64 / Python 3.12.16 / PyMySQL 1.1.2，用真实 Redis 7.4.12 和 MySQL 8.0.46 联调。[测试与扫库代码](verify_trim.py) · [XAUTOCLAIM 官方文档及示例](https://redis.io/docs/latest/commands/xautoclaim/) · [XREADGROUP 空正文例子](https://redis.io/docs/latest/commands/xreadgroup/#what-happens-when-a-pending-message-is-deleted) · [Redis 7.4.12 Streams 源码](https://github.com/redis/redis/blob/7.4.12/src/t_stream.c)。

**没有验证**承运商调用、真实扣库存、Redis 重启/主从/集群、多个扫描器长期公平、端到端只发一次、线上裁剪阈值或自动恢复过期租约。本例没有加第二套发货系统，只展示从同一个可信任务表补回唤醒。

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
