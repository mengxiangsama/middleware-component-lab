# Redis Streams：pending 为零不等于通知发完

**解决什么问题**：订单通知监控只看 `XPENDING`，显示 0；实际上通知组可能一条都没拉取。把不可计算的 `lag=null` 当成 0，也会把未知状态显示成“已处理”。

**怎么使用**：按 Stream 和消费组同时看 `XINFO GROUPS` 的 `lag` 与 `pending`，用 `XPENDING` 查看已投递但没确认的 ID。单独检查消费组的起始游标。运行需要 Bash、curl、tar、sha256sum、GNU Make、C 编译器和 Python 3，脚本只启动回环 Redis 7.4.2，不用 Docker：

```bash
bash labs/redis-stream-group-lag/verify.sh
```

## 接入消费者和监控

1. 消费组建好后，`XREADGROUP ... STREAMS orders >` 拉取此前未投递到该组的记录。成功写入业务结果后才 `XACK`；业务表按稳定事件 ID 去重。延迟较大但 `pending=0` 时，先看消费者有无在拉；`pending>0` 时，再查已投递的记录、空闲时间和失败原因。
2. 需要处理历史积压时，建新组的起点要按业务选择。示例用 `0-0` 从头检查，`$` 从当时末尾开始，只读之后追加的订单。不要在生产随意改组游标来“清除告警”，也不要仅凭 Redis 计数证明下游通知实际发出。
3. `lag` 不可用时保留显式未知值，可看上次送达 ID、Stream 最新 ID 和业务处理位点，再核对实际记录。不要将 NULL 当成 0。这里的指标是在同一隔离试验按顺序查到的；生产同时写入时两条不同命令的读取时间也会有差别。

## 核对结果

在 3 条订单都已进入 Stream 时建组并依次拉取/确认。Redis 7.4.2 实际返回：

| 操作 | lag | pending | 业务含义 |
| --- | ---: | ---: | --- |
| 从头的新组还没拉 | 3 | 0 | 三条未投递。 |
| 拉走前两条，还没确认 | 1 | 2 | 另有一条未投递，两条待确认。 |
| 确认前两条 | 1 | 0 | 仍有一条没拉。 |
| 拉走并确认最后一条 | 0 | 0 | 此次受控批次才全部确认。 |
| 在尾部用 `$` 建组 | 0 | 0 | 既有三条没有投递给此组；追加第四条后第一次拉取只拿到第四条。在首次拉新记录前，本次观察到 lag 为 NULL。 |
| 用中间自定义位置建组 | NULL | 0 | 暂时无法估算；拉到末尾后恢复为 0，此时两条已投递但尚未确认。 |

示例核对真实 Redis 的投递 ID 和两个指标，不运行真实通知程序、集群、生产监控或异常重放。 [XINFO GROUPS](https://redis.io/docs/latest/commands/xinfo-groups/) · [XGROUP CREATE](https://redis.io/docs/latest/commands/xgroup-create/) · [XPENDING](https://redis.io/docs/latest/commands/xpending/)
