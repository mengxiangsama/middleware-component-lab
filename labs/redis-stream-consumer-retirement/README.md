# Redis Streams 发货 Worker 下线：先接管再移除消费者

**解决什么问题？** 发货 Worker A 下线，运维先删除 Redis 消费者。消息正文还在，但该消费者的待确认引用已被删。新 Worker 的正常拉取与超时接管都漏掉旧任务；队列看起来已经清空，入账却少一笔。

**建议怎么使用？** 先确保旧实例已停止接收和写入、不再复用它的消费者名。新实例按消费组接管未完成项，确认旧消费者的待确认列表为空，才用 `XGROUP DELCONSUMER` 移除其记录。Redis 只跟踪交付，业务侧用持久化回执判断有无入账，不靠 `lag=0` 或 `pending=0`。

1. 发货服务按稳定事件 ID 回写回执和件数，同一数据库事务提交后才 `XACK`。本例用 SQLite，已有 MySQL 发货台账时复用[裁剪与补扫示例](../../docs/scenarios/shipment-task-lease-recovery.md#trimmed-notification)。仍可能运行的旧 Worker 要先交接租约或在业务库加代数保护，不把删 Redis 消费者当作停机。
2. 由替换实例使用 `XAUTOCLAIM stream group replacement idle cursor COUNT n` 接管，顺着游标续扫。接管会扫描组内到期待确认项，**不只扫描旧实例**；仅定向迁走旧实例时先用 `XPENDING stream group - + n retired` 选 ID、再用 `XCLAIM`，并重新核对旧实例的待确认项。尚未到最小空闲阈值时等等，不提前删。演练只有单组且已停旧实例，将空闲阈值设 0。
3. 旧实例已停止且 `XPENDING ... retired` 无待确认后，才 `XGROUP DELCONSUMER stream group retired`。预期返回 0；正数是被移除的待确认项数，不是业务已完成数。已误删时保留现场，从已提交业务回执及源事件补扫，不盲目向整个组重置游标。没有可信源时先人工核查。

从仓库根运行，需要 Redis 7.0+ 服务端和同版客户端、Python 3.11+（含 SQLite）。脚本自行启动仅绑定本机的临时 Redis 并清理：

```sh
python3 -B labs/redis-stream-consumer-retirement/verify.py "$(command -v redis-server)" "$(command -v redis-cli)"
```

2026-12-23，OpenAI 托管 Linux x86_64，Redis 8.0.2、SQLite 3.55.0、Python 3.12.16。A 已入账但没确认，B 已交付但未入账，C 尚未交付。先删旧消费者移除 2 个待确认引用，三个正文还在，但 B 不能再被接管；消费 C 后 lag 与 pending 都为 0，业务只有 40 件。先接管再删旧消费者返回 0，已入账 A 不加第二次，补齐 B，最终累计 60 件。不验证健康旧实例并发重连、集群、多下游、定向 XCLAIM 实际流程或业务补偿接入。

[Redis XGROUP DELCONSUMER](https://redis.io/docs/latest/commands/xgroup-delconsumer/) · [Redis XCLAIM](https://redis.io/docs/latest/commands/xclaim/) · [Redis XAUTOCLAIM](https://redis.io/docs/latest/commands/xautoclaim/)。
