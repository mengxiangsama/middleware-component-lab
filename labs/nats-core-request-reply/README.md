# Core NATS + Go 库存请求应答

结算服务需要读取某个 SKU 的库存并决定下一步。Go 调用方把 SKU 发到 NATS subject，NATS Server 将请求交给库存队列组中的一个在线成员，它把库存数量发回请求中的应答 subject。调用方可以区分当前没有订阅者和订阅者未在预算内应答。

## 接入步骤

1. 创建一个 NATS 连接供调用方使用，并为每个库存实例建立单独的连接。库存实例使用 `QueueSubscribe(subject, "inventory-workers", handler)` 订阅同一个 subject 和队列组。该组里的一个成员接收单条请求。实验每次运行分配独立的 subject，避免与其他运行交叉。
2. 调用方用 `RequestWithContext(ctx, subject, payload)` 发送 SKU。NATS Go 客户端准备应答地址。库存实例从请求读出 SKU，用 `msg.Respond(payload)` 返回库存数据。示例用固定库存 `SKU-42 = 7`，响应还带实例名供联调核对。[Go 示例代码](main.go) 页面需要区分缺货号和售罄时，见[应答核对](#stock-reply)。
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

<a id="stock-reply"></a>
## 库存应答没有数量，商品页该显示售罄吗？

**只有明确的零才显示售罄。** 已采用 Core NATS 的页面服务可以在库存客户端加 [lookup](stock.go)。调用方传入带截止时间的上下文、连接、查询主题和非空货号。库存提供方负责按请求货号查库并向请求自带的地址应答。这里用固定数据测试通信与判断，不对接真实库存库。

| 提供方响应或故障 | 调用方处理 |
| --- | --- |
| `{"sku":"SKU-42","worker":"east","available":0}` | 收到合法数量，页面可以显示售罄。正整数表示有库存。 |
| `{"sku":"SKU-42","worker":"east","missing":true}` | `errMissingSKU`，按商品不存在处理，不计作服务故障。 |
| 数量遗漏、空值、负数、非整数、重复键、货号错配或结果矛盾 | `errBadReply`，不提供数量，查响应契约。 |
| `nats.ErrNoResponders` | 当前没有可应答的订阅者，核对主题和在线实例。 |
| `context.DeadlineExceeded` | 调用预算已耗尽，不推断处理端未执行。 |

使用 `errors.Is` 区分错误，错误时返回的库存指针为空。严格的扁平 JSON 契约要求非空 worker、货号匹配，并且只接受单一结果。增加字段时需先协调版本。原 [队列组示例](main.go)里只接受 7 和两个实例名是固定数据的断言，不能照搬为生产库存条件。原例的无应答对照仍用 `Request`，所以返回 `nats.ErrTimeout`。

暂时不可查时提示稍后重试。仅对只读请求在总预算允许时发起有界重查，不能给每轮重置整页预算。新的请求有自己的应答地址。超时不会停止旧处理器，扣库存另需幂等和结果核对。这里不自动重试或切换读源。已有直连库存接口时可先看[调用端隔离和备用读源](../../docs/scenarios/inventory-read-availability.md#read-isolation)，不必为了区分错误引入消息服务。

### 本机联调

按上节启动独立 NATS Server 2.15.3，使用空闲回环端口。以下命令在仓库根执行，示例端口为 14222。需要 Go 1.24+ 和 [模块版本](go.mod)。[联调测试](stock_test.go)为本次查询分配独立主题。不设置 STOCK_TEST_URL 时会跳过，必须看到 PASS 且有下方两条记录。

```sh
(cd labs/nats-core-request-reply && STOCK_TEST_URL=nats://127.0.0.1:14222 go test -mod=readonly -count=1 -v -run '^TestStockOverNATS$' .)
```

2026-12-24，macOS 26.5 arm64，Go 1.24.2、nats.go 1.47.0、NATS Server 2.15.3，单机真实服务、两条独立客户端连接。另执行 `go test -race -mod=readonly -count=3 -v .`（同样设置 STOCK_TEST_URL）、`go vet -mod=readonly ./...` 及原队列组实验，均通过。

```text
no responders, zero and missing distinguished; 11 malformed replies withheld
expired read returned no stock; late zero did not replace fresh seven
```

第一次读取实际送达，600 毫秒内未应答。测试等待第二次请求到达后，先对旧地址返回零并等待服务端处理，再对新地址返回 7。第一次没有数量，第二次只取到 7。该实验只证明应答隔离，不能证明新响应的数据版本一定更新。未验证多节点切换、真实库存新鲜度、页面渲染或下单。停止本次独立服务后再退出。

参考 [发布](https://api.github.com/repos/nats-io/nats-server/releases/tags/v2.15.3)、[应答语义](https://docs.nats.io/nats-concepts/core-nats/reqreply)、[示例](https://examples.nats.io/examples/messaging/request-reply/go)、[客户端](https://raw.githubusercontent.com/nats-io/nats.go/v1.47.0/context.go)。
