# NATS JetStream：长任务仍在处理，不等于已经 ACK

**解决什么问题：** 发货 Worker 生成一个耗时对账包，超过 consumer 的 AckWait。如果没有报告进展，JetStream 可以把同一批消息再交给另一个 Worker，两个实例可能重复处理；提前 ACK 又会把尚未完成的工作报成已完成。

**怎么使用：** 长任务用显式确认的 durable consumer。处理正常推进时按短于 AckWait 的周期调用 `msg.in_progress()` 刷新等待窗口；工作写成后才 `ack_sync()`。处理停滞或超过业务预算就结束续期，让未确认的消息根据重投策略恢复。给业务处理配稳定事件 ID、持久化回执和幂等，续期不替代事务也不保证永不重投。

```sh
NATS_BIN=/path/to/nats-server sh labs/nats-jetstream-ack-progress-export/verify.sh
```

用官方 nats-server 2.12.6、Python 3 和 pip；测试脚本安装隔离的 nats-py 2.13.0 并启动独立回环 JetStream。AckWait 为 1 秒，两条独立客户端连接共用一个 consumer。不开续期，另一连接读到相同 ID（第 2 次交付）；每 0.2 秒报告进度时另一连接等待 1.6 秒未读到重投，待确认仍是 1。模拟完成 7 件后发送同步确认，待确认才为 0。未测试生产队列、网络故障、实际事务或处理进程停顿的性能边界。

[NATS 交付与确认](https://docs.nats.io/learn/jetstream/delivery-and-acknowledgment) · [nats.py in_progress](https://github.com/nats-io/nats.py/blob/v2.13.0/nats/aio/msg.py) · [上游 consumer 实现](https://github.com/nats-io/nats-server/blob/v2.12.6/server/consumer.go)
