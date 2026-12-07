# Redis Streams：两个消费组都确认后再裁剪订单消息

**解决什么问题**：同一条订单事件既要扣库存又要发通知。库存先做完，通知发送失败时，裁剪不应让通知组失去重试所需的订单正文。

**怎么使用**：Redis Open Source 8.2 起支持按消费组确认状态裁剪。在 Redis 8.4.9 的隔离实例运行 `bash labs/redis-stream-trim-acks/verify.sh`。需要 Bash、Python 3、curl、tar、sha256sum、GNU Make 和 C 编译工具链。脚本校验官方源码包，构建同版 Redis 与 CLI，只在本机回环地址启动临时 Redis，结束后移除源码、二进制和日志。不需要 Docker。

## 在哪里接入

1. 下单服务在 Stream 写入事件 ID、订单 ID 和各消费者实际需要的字段。库存服务和通知服务分别使用独立消费组，不能用同一个组来期待两个服务都收到同一条消息。
2. 消费者先提交业务结果，避免重投时重复扣减或发送，再用 `XACK` 确认。返回值是本次确认的条数，不等于业务落地；业务幂等仍需独立的持久记录。
3. 运维裁剪时明确指定策略。选 `ACKED` 可以把尚需处理的正文留给较慢的组；同时检查 `XLEN`、各组的待确认数量和未投递积压，容量目标可能暂时达不到。为长期停滞的消费组设告警，再按业务决定恢复、归档还是退役，而不是将策略直接改为删正文。

同版 CLI 中，可先建独立 Stream 再按下面的顺序操作（在本例脚本中由断言完成）：

```text
XADD orders:demo 1000-0 order_id order-101
XADD orders:demo 2000-0 order_id order-102
XADD orders:demo 3000-0 order_id order-103
XGROUP CREATE orders:demo inventory 0
XGROUP CREATE orders:demo notify 0
XREADGROUP GROUP inventory worker STREAMS orders:demo >
XREADGROUP GROUP notify worker STREAMS orders:demo >
XACK orders:demo inventory 1000-0 2000-0
XACK orders:demo notify 1000-0
XTRIM orders:demo MAXLEN = 1 ACKED
XRANGE orders:demo - +
XPENDING orders:demo notify - + 10
XREADGROUP GROUP notify worker STREAMS orders:demo 0
XACK orders:demo notify 2000-0
XTRIM orders:demo MAXLEN = 1 ACKED
```

## 核对结果

下面三组使用同样的初始状态：两组都确认了事件 1000，只有库存组确认了事件 2000，两组都没确认事件 3000。

| 策略 | 第一次删掉 | 通知组如何看见事件 2000 |
| --- | ---: | --- |
| `ACKED` | 1 条 | 待确认引用和正文都在，能读到 `order-102`；通知组确认后下一次裁剪再删 1 条。 |
| `KEEPREF`（默认） | 2 条 | ID 仍在待确认列表；重读该 ID 时正文是空。 |
| `DELREF` | 2 条 | 正文和待确认引用都已删除，重读只能看到事件 3000。 |

本实验运行真实 Redis，核对删除条数、`XRANGE` 存留 ID、两组 `XPENDING` 和通知组重读正文。未测试 Redis Cluster、近似裁剪、生产吞吐或真实扣库存和发通知。如果业务要求长期重放或恢复已删的事件，应另有持久事件表或归档，不能依赖待确认列表保存正文。

[Redis XTRIM](https://redis.io/docs/latest/commands/xtrim/) · [XREADGROUP](https://redis.io/docs/latest/commands/xreadgroup/) · [官方源码校验值](https://github.com/redis/redis-hashes/blob/master/README)
