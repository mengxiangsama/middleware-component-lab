# NATS JetStream + Go 发货事件发布重试去重

## 在项目中解决什么问题

发货服务把 `shipments.dispatched` 发布给下游。网络超时后，发布方可能收不到 `PubAck`，而 JetStream 已经把事件写进 Stream。Go 发布方给每个业务事件保存稳定的消息 ID。只要重试发生在 Stream 的去重窗口内，JetStream 就返回原来的序号和 `Duplicate=true`，避免把同一事件再写一次。[JetStream 发布和重试](https://docs.nats.io/learn/jetstream/publishing#avoiding-duplicate-writes)

| 组件 | 分工 |
| --- | --- |
| NATS JetStream | 保存消息，通过 `Nats-Msg-Id` 在配置的时间内识别重复发布，并返回 `PubAck`。 |
| Go 发货服务 | 生成并保留事件 ID 与原始内容，按发布结果重试。对同一事件的每次重试都复用相同 ID。 |
| 下游数据库 | 用业务事件 ID 唯一约束和事务防止重复处理，包括过了发布去重窗口后再次存入的事件。[JetStream + SQLite 消费幂等](../nats-jetstream-sqlite/README.md) |

## 怎么使用

1. 为 `shipments.dispatched` 创建 Stream，在 `StreamConfig.Duplicates` 配置去重窗口。实验设为 5 秒，方便观察到期。接入项目时按发布重试的最长时间和事件量评估窗口。[Stream 配置说明](https://docs.nats.io/learn/jetstream/your-first-stream)
2. 第一次发布时保存事件 ID，例如 `shipment-dispatched:SHP-1042`。调用 `js.Publish(ctx, subject, body, jetstream.WithMsgID(eventID))`，Go 客户端设置 `Nats-Msg-Id`。确认超时后，使用刚才保存的 ID 和内容再次发布。[Go 发布接口](https://github.com/nats-io/nats.go/blob/v1.49.0/jetstream/publish.go) · [JetStream 消息头](https://docs.nats.io/reference/jetstream/api/headers/)
3. `PubAck` 返回写入结果。`Duplicate=true` 时，确认里带的是原来的 Stream 序号，不能据此断言新主题或新正文已保存。超过窗口重发可能得到新的序号，因此下游按独立事件 ID 判重，并在业务事务提交后再发送消费确认。[JetStream 发布与消费确认](https://docs.nats.io/learn/jetstream/publishing#stored-versus-delivered)

## 怎么运行和验证

需要 Go 1.24+ 和官方 NATS Server 2.15.3。下载对应平台的二进制并校验发布页的 SHA-256，加入 `PATH` 或通过 `NATS_SERVER` 指向它。从仓库根目录执行以下命令。[NATS Server 2.15.3 官方发布](https://github.com/nats-io/nats-server/releases/tag/v2.15.3)

```sh
NATS_SERVER=/path/to/nats-server sh labs/nats-jetstream-publish-dedup/verify.sh
```

脚本在 `127.0.0.1` 的随机端口启动单节点 NATS Server，打开 JetStream，并在临时目录保存 Stream 数据。第一次发布把应答地址设为未被订阅的 inbox，模拟 `PubAck` 没到达发布方。另一条连接按 Stream 序号读回原消息，确认服务端已保存。窗口结束的测试额外等 750 毫秒，让发布时刻避开恰好到期的边界。脚本退出后停止服务并清理数据。[Go 实验代码](main.go)

| 操作 | 实测结果 |
| --- | --- |
| 首次发布 `SHP-1042`，发布方未收到确认 | Stream 已保存序号 `1`，内容是 `warehouse=east`。 |
| 窗口内用同一 ID 再发，测试将内容改为 `warehouse=west` | `Duplicate=true`，返回序号 `1`。Stream 仍为 1 条，内容保留 `east`。 |
| 发布不同 ID 的 `SHP-1043` | `Duplicate=false`，序号 `2`。 |
| 等窗口过后再发送原 `SHP-1042` | `Duplicate=false`，序号 `3`。Stream 内共 3 条，序号 `1` 与 `3` 是相同发货事件。 |

2026-12-03 在 macOS 26.5 ARM64、Go 1.24.2、nats.go 1.49.0 和 NATS Server 2.15.3 上实测，以上结果全部通过。[nats.go 1.49.0 官方发布](https://github.com/nats-io/nats.go/releases/tag/v1.49.0)

<a id="subject-collision"></a>
## 为什么撤销拿到确认，流里却只有发货？

[发货事件场景](../../docs/scenarios/shipment-outbox-event.md#subject-collision)中，两种动作共用一个 Stream。建议在写 Outbox 时为每次业务变更分配唯一且不变的事件 ID。运单号用于关联，同一动作可能发生多次时也要区分版本或使用独立行号。发布器从该行读取主题、ID 和固定正文，拒绝同 ID 改投其他内容。

按上方命令运行。[入口](main.go)完成原来的窗口测试后，[跨主题核验](scope.go)在独立的文件流 `LIFECYCLE` 中使用 5 秒去重窗口。每步核对 PubAck、消息总数，并按返回序号读取主题、消息 ID 和完整正文。

2026-12-24 在 macOS 26.5 arm64、Go 1.24.2、nats.go 1.49.0、NATS Server 2.15.3 上两次启动独立实例，均得到以下结果。

```text
publish=lifecycle.dispatched id=SHP-1044 duplicate=false seq=1 stored=lifecycle.dispatched count=1
publish=lifecycle.cancelled id=SHP-1044 duplicate=true seq=1 stored=lifecycle.dispatched count=1
publish=lifecycle.cancelled id=cancel:outbox-817 duplicate=false seq=2 stored=lifecycle.cancelled count=2
publish=lifecycle.cancelled id=cancel:outbox-817 duplicate=true seq=2 stored=lifecycle.cancelled count=2
```

第二行是故意制造的错投。即使主题和正文都变了，序号 1 仍是发货。第三行使用预先指定的撤销事件 ID 补发，第四行同内容重试没有新增记录。这里只验证发布和读回，未接数据库或执行实际撤销。检测到冲突时先核对原单和下游记录，禁止遇到重复就随机换 ID。

官方资料 · [去重](https://docs.nats.io/learn/jetstream/publishing) · [实现](https://raw.githubusercontent.com/nats-io/nats-server/v2.15.3/server/stream.go) · [发布示例](https://raw.githubusercontent.com/nats-io/nats.go/v1.49.0/jetstream/README.md)
