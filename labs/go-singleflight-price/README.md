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
