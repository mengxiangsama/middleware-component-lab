# Valkey Streams + SQLite：接管未确认的库存事件

## 解决什么问题，怎么使用

处理库存预留时，Worker A 把库存从 7 件扣到 5 件并提交，但还没确认消息就退出。Worker B 要能接管旧消息，但不能再把库存扣到 3 件。Valkey 的消费者组维护待确认消息和归属；SQLite 在同一事务中写事件去重记录与实际库存。业务提交成功（或确认已处理）后，才向 Valkey 确认。

准备 Python 3.11+ 和 Valkey 8.1.12 的 `valkey-server`、`valkey-cli`。例如从官方 8.1.12 源码目录运行 `make -j4 MALLOC=libc BUILD_TLS=no OPT=-O2 valkey-server valkey-cli`。从本仓库根目录运行：

```sh
python3 -B labs/valkey-stream-stock-reclaim/verify.py \
  /path/to/valkey-server /path/to/valkey-cli
```

## 接入步骤

1. 按库存事件建立 Stream 和消费者组。用 `XREADGROUP GROUP ... STREAMS key >` 读未交付的新消息，带上稳定的业务 `event_id`，不要用易变的重投次数做去重标识。
2. 在 SQL 事务中写唯一事件标识；仅首次写入时改库存，随后一起提交。样例固定是一条合法、库存充足的扣减事件；实际接入还需校验额度、SKU、数量及同一事件 ID 的内容一致性。
3. 另设接管循环：根据处理耗时设定 `min-idle-time`，用 `XAUTOCLAIM key group worker threshold cursor COUNT n` 扫描并沿用返回的游标。一轮游标回到 `0-0` 后，稍后再从头扫描；空批并不证明以后没有待接管条目。
4. 接管者也走相同 SQL 事务，提交后 `XACK`。重复消息不重复改库存，但可确认。确认只移除当前消费者组的待确认项，不删除 Stream 条目。

## 如何核对

示例启动真实回环 Valkey（关持久化）和独立临时 SQLite。A 提交后刻意不确认；B 普通读不到旧消息，未够空闲阈值时也接管不到。测试用 `XCLAIM ... IDLE ... JUSTID` 设置模拟闲置时间，不等待真实故障超时。然后 B 取得同一消息，投递次数变为 2，库存保持 5；B 确认后待处理为 0、Stream 仍有 1 条。数据库状态由独立读连接核对。

这里只测试本地两个消费者名和一个有效事件，不实际杀 Worker，不覆盖 Valkey 重启、消息修剪、集群或生产并发。接管不是互斥锁；慢 Worker 可能仍在运行，不能据此省掉业务幂等。

[Valkey XAUTOCLAIM](https://valkey.io/commands/xautoclaim/) · [Valkey XACK](https://valkey.io/commands/xack/) · [官方消费者组测试](https://github.com/valkey-io/valkey/blob/8.1.12/tests/unit/type/stream-cgroups.tcl)
