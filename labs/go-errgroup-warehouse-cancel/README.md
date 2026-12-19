# Go 拆单运费合计与并行询价取消

**解决什么业务问题？** 东西两仓都要发货。西仓 HTTP 200 缺少金额时，不能让默认零值变成免运费。顾客断开时，两仓在途询价也应尽快停止。

**建议怎么使用？** 用同一次请求的截止时间并查两仓，校验两份完整金额再求和。若同一包裹任选一个承运商即可，优先看[首个有效报价](../../docs/scenarios/carrier-quote-deadline.md#first-valid-quote)，一家失败后仍可继续等另一家。

| 组件 | 在项目中的用法 |
| --- | --- |
| 报价入口 | 传入父请求的 context 和统一超时，调用 [FetchQuotes](quotes.go) 同时查多个仓库。 |
| `golang.org/x/sync/errgroup` | 等待各并行任务。首个明确错误会取消派生 context，并成为 `Wait()` 的返回错误。 |
| Go `net/http` | 每个请求通过 `NewRequestWithContext` 绑定派生 context。仓库的业务处理可观察 HTTP 请求被取消。 |

<a id="required-quotes"></a>

## 如何接入结算页

假设已按同一份购物车拆好包裹，东、西仓都要发货，币种一致。把 [CheckoutHandler](checkout.go) 挂到结算服务的只读询价路由。固定线路示例可在本包按下面的方式注册。动态拆单时，在每次请求内从可信的履约计划确定仓库集合和询价参数，核对每个包裹都已映射。不要让买家传入请求地址。

```go
mux.Handle("GET /quote", CheckoutHandler(client, []Warehouse{
    {Name: "east", QuoteURL: eastURL},
    {Name: "west", QuoteURL: westURL},
}, 800*time.Millisecond))
```

1. 复用支持 context 的 HTTP 客户端。每次询价从入站 `r.Context()` 单独派生预算。示例中的 800 毫秒只用于演示。两仓共用一次截止时间，每个请求一组 goroutine，只适合规模有上限的线路。
2. [FetchQuotes 和 readQuote](quotes.go) 对每仓要求 HTTP 200、收到完整正文、最多 4096 字节，且只有一个 `cents` 字段，值为本机 `int` 能表示的非负整数分。允许 `{"cents":0}`。严格拒绝多余字段和重复键，接不同契约时先适配并校验币种、购物车版本及报价有效期，不能直接放宽解码。
3. 各仓写自己的结果位置。任一失败会触发同组取消，`Wait` 要等所有任务退出，同时出错时不要依赖报错顺序。只在全部成功且合计不溢出时返回总分。缺价或溢出返回 502，结算预算耗尽返回 504，前端应提示重新询价，不能显示免运费或沿用旧总价。
4. 断开连接会在本次直连实验中取消仍在途的请求。重复询价会重新查询两仓，调用端要按购物车版本丢弃晚到结果。示例没有业务层自动重试、去重或费用补偿。若查询计费，先核对供应方的计费与幂等规则，已发请求仍可能收费。已经提交运单时要按[原单号核对结果](../../docs/scenarios/carrier-create-unknown.md)。

## 复现与结果核对

从仓库根目录执行。需要 Go 1.26 及以上和 [x/sync v0.25.0](go.mod)，竞态检测需要启用 cgo 并具备相应编译器。测试自行启动并关闭本机回环服务，无需仓库账号。

```sh
go -C labs/go-errgroup-warehouse-cancel test -count=3 -v .
go -C labs/go-errgroup-warehouse-cancel vet ./...
go -C labs/go-errgroup-warehouse-cancel test -race -count=1 -v .
go -C labs/go-errgroup-warehouse-cancel test -race -count=25 -run 'TestCallerDisconnect|TestMissingAmountCancelsSibling' .
```

2026-12-20 在 macOS 26.5 arm64、Go 1.26.11 和 x/sync v0.25.0 上通过。使用真实 HTTP/1.1 回环连接、合成运费。[结算测试](checkout_test.go) 与[原并行查询测试](quotes_test.go)共 6 项，连续三轮通过。`go vet` 与全套竞态检测通过。另在竞态检测下重复运行两个取消用例各 25 次，均通过。

| 输入或故障 | 如何确认 |
| --- | --- |
| 东仓 4900 分，西仓 200 但正文为 `{}` | 修复前同一输入得到 4900 和 0。现在 `TestRequiredAmounts` 拒绝包括缺值、null、负数、重复金额和多段 JSON 在内的 15 种正文，空列表、空白仓名和重复仓名也被拒。显式 0 分仍可合计 4900，合计溢出返回 502。 |
| 东仓仍在等，西仓返回 `{}` 或 503 | `TestMissingAmountCancelsSibling` 核对 502、没有部分报价、东仓观察到取消。[原用例](quotes_test.go)仍返回西仓 503 错误并取消东仓，两仓正常时按序得到 4900、5200。 |
| 顾客断开，东仓已刷新完整 JSON 却未结束正文，西仓还没发响应头 | `TestCallerDisconnect` 等两路在途，另一笔并发询价正常返回 10100 分。确认两路尚未取消后关闭首笔调用方 TCP，两个仓库都观察到取消，下一笔仍得 10100。 |
| 顾客仍在等，东仓一直不结束正文 | `TestIncompleteBodyDeadline` 在 800 毫秒预算到期后返回 504，东仓观察到取消。使用同一入口重查得到 10100 分。 |

仅验证受控的直接连接。未覆盖实际浏览器、代理转发、HTTP/2、真实计费、跨机截止时间、购物车版本绑定和下单锁价。

## 官方资料

- [errgroup.WithContext](https://pkg.go.dev/golang.org/x/sync/errgroup#WithContext)
- [入站连接取消与出站 HTTP 请求](https://pkg.go.dev/net/http#Request.Context)
- [encoding/json 解码行为](https://pkg.go.dev/encoding/json#Unmarshal) · [errgroup 并行示例](https://github.com/golang/sync/blob/v0.25.0/errgroup/errgroup_example_md5all_test.go)
