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
