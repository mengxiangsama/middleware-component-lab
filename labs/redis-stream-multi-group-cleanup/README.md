# 货已发，计费组还没消费：不要提前删除 Redis Stream 消息

**解决什么问题？** 同一张发货单有仓库和计费两个消费组。仓库先完成 12 件，随手 `XACK` 再 `XDEL`，尚未读消息的计费组随即失去正文，账上没有这 12 件。

**建议怎么使用？** 如果同一 Stream 的所有必需消费组已经建立，并且用 Redis 8.2+，每个组在其业务事务提交后执行 `XACKDEL ... ACKED`。这样本组先确认，只有所有现有组都已读并确认才删除正文。两个组各保留独立的持久业务回执，Redis 实际有无正文不替代结算对账。

## 接入与运维

1. 发布前建立发货和计费组，明确起始游标，把必需组作为发布和变更前置检查。消费者先按业务事件号在本组的收件账落幂等结果，再确认消息；别用 Stream ID 替代业务事件号。示例 SQLite 真实写入每组 12 件，重复交付不增加。
2. **不要省略 ACKED**。默认 KEEPREF 和 DELREF 都不保证为尚未消费的组保留正文。执行 `XACKDEL shipment warehouse ACKED IDS 1 <stream_id>`：结果数组中 2 表示本组已确认但正文未删；后一个组完全确认后，本例返回 1 并删除。不要因 2 一直重做仓库业务。
3. 计费可能已提交却没确认。按业务允许的空闲阈值接管待确认消息（示例用 0 毫秒仅为确定性），查原号并去重，再确认。若组长时间不推进，监控积压、待确认、最旧未完事件与持久对账。不能为了释放空间直接删必需组、强裁剪或设置会提前淘汰正文的策略。
4. 仅等待 Redis 当前存在的组。先删除或之后才建立的计费组不能保护历史正文；新组补历史应从持久发货账／Outbox 重放。已裁剪的旧任务走[权威库补扫](../../docs/scenarios/shipment-task-lease-recovery.md#trimmed-notification)，不是重设 ACK 就能恢复。

旧 Redis 可以先只用 XACK，统一清理方依据所有必需组的业务回执和保留期处理；有独立留存和恢复需求时，可按组各用一条流，由同一持久 Outbox 负责补投。本实验未对后两种方案做联调。

## 运行和核对

需要 Linux 上的 Redis 8.2.2 `redis-server` 和 `redis-cli`、Python 3 的 SQLite 标准库。进程只监听回环，不连已有 Redis，不建容器。

```sh
python3 -B labs/redis-stream-multi-group-cleanup/verify.py /absolute/path/to/redis-8.2.2/src
```

[运行与业务断言](verify.py)用同一件案例做三个隔离 Stream：先删漏计费；ACKED 等两组，计费提交后被重领也只入 12 件；迟建组不能补读。核对的是两份回执和实际 Redis 响应，不只比较 stream 长度。未接真实仓库、计费服务、Redis Cluster、主从、AOF 或真实停止进程后的重投。

- [Redis XACKDEL 语法及返回值](https://redis.io/docs/latest/commands/xackdel/)
- [Redis XAUTOCLAIM](https://redis.io/docs/latest/commands/xautoclaim/)
- [8.2.2 官方发布](https://github.com/redis/redis/releases/tag/8.2.2)

### 实测输出

2026-12-24 北京时间 03:00，OpenAI 托管 Linux x86_64，Python 3.12.16 与 SQLite 3.55.0。Redis 8.2.2 由官方发行源码在独立目录执行 `make -C redis-8.2.2/src -j6 MALLOC=libc OPT=-O2 BUILD_TLS=no redis-server redis-cli` 构建；只用于本机回环实验。以下为完整业务断言通过时的输出：

```text
XACK + XDEL: warehouse=12, billing has no message or receipt
ACKED replies 2 then 1; both groups=12, billing redelivery inserts 0
billing registered after deletion: no backfill from this stream
```
