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

以上是直连实测。经单层 NGINX 的情况见下节。未覆盖实际浏览器、HTTP/2、真实计费、跨机截止时间、购物车版本绑定和下单锁价。

<a id="proxy-abort"></a>

## 结算页已取消，为什么经 NGINX 的两仓询价还在跑？

**解决什么业务问题？** 顾客改地址后放弃旧询价。前端收到了 `AbortError`，不知道代理有没有断开到结算服务的连接。有时 NGINX 的 `$status` 和 `$upstream_status` 都是 504，也要查清哪一段先超时。

**建议怎么使用？** 只读且不共享结果的报价，通常希望随顾客离开而停止。在该路径保留 `proxy_ignore_client_abort off`，Go 仍给每笔结算设置独立预算。如果需要后台保留结果，先评估继续查询的资源和计费成本。`on` 允许本例继续等上游，不能提供可靠的任务交付。已提交的运单要[按原号查单](../../docs/scenarios/carrier-create-unknown.md)。

### 逐跳检查

1. [Node.js 调用方](testdata/buyer.mjs)把 `AbortController.signal` 传给 `fetch`。两仓都在途后，测试才通知它执行 `abort()`，Node 进程继续存活。另两组让调用方等到收到 HTTP 响应，区分请求取消和收到错误状态。
2. [NGINX 配置模板](testdata/quote.conf)只代理 `/quote`，禁用代理缓存和换上游重试。两组主动取消实验只切换 `proxy_ignore_client_abort`。要由业务层先给出错误，可让代理读超时留出余量，同时保留应用的总时限。`proxy_read_timeout` 限制两次读取之间的空闲时间，持续有数据时并不限制总时长。
3. [结算服务](checkout.go)沿用入站 context 和统一的 2 秒测试预算。[并查两仓](quotes.go)时东仓发出 JSON 但不结束正文，西仓不发响应头。用[真实代理测试](proxy_test.go)在外层 HTTP 处理器返回**之前**读取入站 context、结算写出的状态和耗时。返回之后 Go 自己也会取消 context，事后读取无法判断取消来源。
4. 四组都确认两仓处理器最终观察到取消，再通过同一代理发起新询价，得到 10100 分和日志 `200 200`。这笔新请求由测试主动发起。旧报价不能覆盖新购物车，已经送达仓库的请求仍可能被计费。

### 运行代理联调

使用 Go 1.26、[x/sync v0.25.0](go.mod)、Node.js 22 和独立 NGINX 可执行文件。普通 `go test` 只跑直连用例。先在已构建的 NGINX 源码目录执行 `export NGINX_BIN="$PWD/objs/nginx"`，再回到仓库根目录运行下列命令。测试自行创建回环端口、独立前缀和日志，退出时停止子进程并删除临时目录。不要重载已有服务。

```sh
"$NGINX_BIN" -v
node --version
go -C labs/go-errgroup-warehouse-cancel test -tags=nginx -count=3 -v -run '^TestQuoteProxyAbort$' .
go -C labs/go-errgroup-warehouse-cancel vet -tags=nginx ./...
go -C labs/go-errgroup-warehouse-cancel test -race -tags=nginx -count=1 -v .
```

本次从 [NGINX 1.28.0 官方源包](https://nginx.org/download/nginx-1.28.0.tar.gz)独立构建，SHA-256 为 `c6b5c6b086c0df9d3ca3ff5e084c1d0ef909e6038279c71c1c3e985f576ff76a`。如需复现，在已核对的源码目录执行下列命令，使用生成的 `objs/nginx`，无需安装。

```sh
./configure --prefix="$PWD/local" --without-http_rewrite_module --without-http_gzip_module \
  --without-http_uwsgi_module --without-http_scgi_module --without-http_fastcgi_module \
  --with-cc-opt=-Wno-error=deprecated-declarations
make -j3
```

### 结果核对

2026-12-20 在 macOS 26.5 arm64 上使用 Apple clang 21.0.0、NGINX 1.28.0、Node.js 22.16.0、Go 1.26.11 和 x/sync v0.25.0 实测。四组重复三次、带标签的 vet 与全套竞态检测均通过。下表耗时取一次运行的结算处理器观测，精确毫秒数不作断言。

| 调用方与配置 | fetch 结果 | NGINX 状态与上游状态 | 结算服务观察 |
| --- | --- | --- | --- |
| 主动取消，off，读超时 8 秒 | AbortError | `499 -` | 入站取消，未写状态，约 2 毫秒退出 |
| 主动取消，on，读超时 8 秒 | AbortError | `504 504` | 入站仍有效，约 2 秒由结算写出 504 |
| 保持连接，off，读超时 600 毫秒 | HTTP 504 | `504 504` | 入站取消，未写状态，约 600 毫秒退出 |
| 保持连接，off，读超时 8 秒 | HTTP 504 | `504 504` | 入站仍有效，约 2 秒由结算写出 504 |

日志中的 `checkoutStatus=0` 表示结算处理器没有写状态码。第二行的调用方早已放弃，无法据代理日志推断它收到了 504。最后两行要结合入站取消状态和应用写出记录判断谁先到期。这里只测单层代理、无缓存、HTTP/1.1 回环与合成运费。未验证真实浏览器关闭页面、HTTP/2、多级网关、跨机故障或实际收费。

[NGINX 客户端断开处理](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_ignore_client_abort) · [代理读超时](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_read_timeout) · [Node.js AbortController](https://nodejs.org/docs/latest-v22.x/api/globals.html#class-abortcontroller) · [Go 入站请求取消](https://pkg.go.dev/net/http#Request.Context)

## 官方资料

- [errgroup.WithContext](https://pkg.go.dev/golang.org/x/sync/errgroup#WithContext)
- [入站连接取消与出站 HTTP 请求](https://pkg.go.dev/net/http#Request.Context)
- [encoding/json 解码行为](https://pkg.go.dev/encoding/json#Unmarshal) · [errgroup 并行示例](https://github.com/golang/sync/blob/v0.25.0/errgroup/errgroup_example_md5all_test.go)
