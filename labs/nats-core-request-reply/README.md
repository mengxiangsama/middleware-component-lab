# Core NATS + Go 库存请求应答

结算服务需要读取某个 SKU 的库存并决定下一步。Go 调用方把 SKU 发到 NATS subject，NATS Server 将请求交给库存队列组中的一个在线成员，它把库存数量发回请求中的应答 subject。调用方可以区分当前没有订阅者和订阅者未在预算内应答。

## 接入步骤

1. 创建一个 NATS 连接供调用方使用，并为每个库存实例建立单独的连接。库存实例使用 `QueueSubscribe(subject, "inventory-workers", handler)` 订阅同一个 subject 和队列组。该组里的一个成员接收单条请求。实验每次运行分配独立的 subject，避免与其他运行交叉。
2. 调用方用 `Request(subject, payload, timeout)` 发送 SKU。NATS Go 客户端准备应答地址。库存实例从请求读出 SKU，用 `msg.Respond(payload)` 返回库存数据。示例用固定库存 `SKU-42 = 7`，响应还带实例名供联调核对。[Go 示例代码](main.go)
3. 用 `FlushTimeout` 确认订阅或取消订阅已经处理，再发下一条请求。核对实际投递数时，先在请求连接上确认发布已由 Broker 处理，再等各处理实例已排队的回调结束。[nats.go 1.47.0 API](https://pkg.go.dev/github.com/nats-io/nats.go@v1.47.0)

## 运行与验证

准备 Go 1.24+ 和 [NATS Server 2.15.3](https://github.com/nats-io/nats-server/releases/tag/v2.15.3)。下载与系统匹配的上游二进制并校验 SHA-256。在第一个终端启动只监听本机的 Broker，准备为整个实验保持运行。

```sh
nats-server -a 127.0.0.1 -p 14222
```

在第二个终端进入仓库根目录并运行以下命令。

```sh
(cd labs/nats-core-request-reply && go run -mod=readonly . -url nats://127.0.0.1:14222)
```

| 场景 | 检查结果 |
| --- | --- |
| 同组两个在线库存实例 | 返回 SKU 和库存 7，两个实例实际合计接收一条请求。 |
| 取消第一个应答实例的订阅 | 第二次请求由另一实例接收，仍返回库存 7。 |
| 两个库存实例都退出订阅 | 调用方得到 `nats.ErrNoResponders`。 |
| 注册一个会接收但不应答的订阅 | 订阅实际收到同一个 SKU 和应答地址，调用方等待 600 毫秒预算后得到 `nats.ErrTimeout`。 |

2026-11-30 在 macOS 26.5 ARM64、Go 1.24.2、nats.go 1.47.0 和校验过的 NATS Server 2.15.3 上联调。Broker 是单独的本地进程，两个处理实例和调用方使用三条独立连接。以上断言通过后程序正常退出，用 Ctrl+C 停止第一个终端的 Broker。

`ErrTimeout` 表示调用方在预算内没有拿到应答。示例核对了订阅端实际收到的请求，业务写入重试要另按幂等键核对。验证范围是单 Broker、同组在线订阅、订阅变更和调用端等待。需要持久保存付款事件并处理重投时，可运行 [NATS JetStream + SQLite](../nats-jetstream-sqlite/README.md)。

## 官方资料

- [Core NATS 请求应答](https://docs.nats.io/learn/core-nats/request-reply/) · [官方 Go 示例](https://examples.nats.io/examples/messaging/request-reply/go)
- [队列组](https://docs.nats.io/learn/core-nats/queue-groups/) · [nats.go 1.47.0 请求 API](https://pkg.go.dev/github.com/nats-io/nats.go@v1.47.0#Conn.Request)
- [NATS Server 2.15.3 官方仓库及发布](https://github.com/nats-io/nats-server/releases/tag/v2.15.3)
