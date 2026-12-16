# Go singleflight + HTTP 合并热点商品查价

## 在项目中解决什么问题

热点商品的缓存刚失效时，同一个 API 实例可能同时收到多个查价请求。让它们按商品键共享一次 HTTP 回源，可以减少上游收到的重复请求。Go 的 `singleflight.Group` 负责合并在途调用，`net/http` 负责向价格服务查询。每个调用方可以单独停止等待，共享请求按自己的超时结束。

## 怎么使用

1. 准备 Go 1.24，加入 `golang.org/x/sync v0.19.0`。在同一进程中复用一个 `PriceLoader`，给它传入 HTTP Client、价格接口地址和回源超时。[模块依赖](go.mod) · [Go 包文档](https://pkg.go.dev/golang.org/x/sync@v0.19.0/singleflight)
2. 查价时用 `loader.Load(ctx, sku)`。在加载器内部，对商品键调用 `Group.DoChan`，共享函数发出 `GET /price?sku=SKU-101` 并解析 `priceCents`。如果价格也取决于币种或租户，商品合并键应包含这些决定结果的字段。[加载器代码](price.go)
3. 调用方通过 `select` 接收一个共享结果或响应自己的 `ctx.Done()`。回源使用独立的 5 秒超时，因此首个等待方取消后，已在等待的其他调用方还能收到价格。共享函数结束后，再调用会重新查询上游。每个进程各有自己的 `Group`。[DoChan 源码](https://github.com/golang/sync/blob/v0.19.0/singleflight/singleflight.go)

## 怎么运行和验证

从仓库根目录执行。[集成测试](price_test.go) 会启动本机 HTTP 价格服务，通过实际收到的请求数核对合并。

```sh
cd labs/go-singleflight-price
go test -mod=readonly -race -v ./...
```

| 操作 | 结果 |
| --- | --- |
| 首个调用发起回源，另外两次查询相同商品 | 上游累计收到 1 次 GET。 |
| 首个调用在响应前取消 | 它得到 `context.Canceled`，另外两次仍在等待。 |
| 上游返回价格 | 两个等待方都收到 `1280` 分，上游累计仍是 1 次。 |
| 上一轮结束后再次查询 | 得到新价格 `1290` 分，上游累计变为 2 次。 |

验证范围为一个应用实例、同一商品键的并发请求合并和调用方取消。缓存系统可在未命中时调用该加载器，缓存命中、过期和跨实例传播由对应的缓存方案处理。

2026-12-01 在 macOS 26.5 ARM64、Go 1.24.2 上实测，`go vet -mod=readonly ./...` 通过，使用 `-race -count=50` 连续 50 次验证通过。

## 官方资料

- [Go singleflight 包和官方示例](https://pkg.go.dev/golang.org/x/sync@v0.19.0/singleflight)
- [v0.19.0 上游仓库](https://github.com/golang/sync/tree/v0.19.0)

<a id="scoped-price-flight"></a>

## 同一 SKU 的游客与会员报价不能共用一次查询

**解决什么业务问题？** 公开价格 ¥10.50，会员活动价为真实 ¥0。如果两个请求同时回源，只按 SKU 的合并键无法区分报价。预期两种价格保持独立，但同范围的并发仍只查一次。

**建议怎么使用？** 在身份和会员资格由业务服务验证后，调用 `LoadScoped(ctx, sku, "public")` 或 `LoadScoped(ctx, sku, "member")`；示例假设会员档内完全同价。不要信任从浏览器直接传来的报价范围。合并键用结构化编码的 SKU 和范围；上游按范围查价，返回 `{"segment":"public","priceCents":1050}`，加载器核对响应范围、不符就报错。原 `Load` 仅适合价格不因调用者变化的入口。

- 若不同会员优惠不同，分开查询，或只合并公开基础价再按账号应用优惠；不会因为登录态都为「会员」就共享券价。
- 如果有共享 HTTP 缓存还需要单独设计键、禁缓存或失效；这个 Go 组件只合并一个进程内的在途调用，不存回源结果。租户、币种、地区或策略版本影响报价时也必须划分范围。
- 调用方仍可取消自己的等待；不要在负载或超时故障下将无报价当作 ¥0。本例对上游缺失或返回不同报价范围失败，不做默认降级。

```sh
cd labs/go-singleflight-price
go test -mod=readonly -race -count=10 -timeout=65s -v ./...
go vet -mod=readonly ./...
```

[并发测试](audience_test.go)：分别阻塞游客或会员的第一个 HTTP 响应，同范围第二个调用加入等待，同时另一范围必须先返回自己的价格。两种顺序都是 3 个调用、2 次 HTTP 请求，游客 1050 分、会员 0 分。错档或缺档响应拒绝；原首个调用取消和后续重新回源案例仍通过。2026-12-16，OpenAI 托管 Linux x86_64、Go 1.24.12 与官方 x/sync v0.19.0；仅合成回环报价，未验证真实认证、个性券、持久缓存、代理或集群。
