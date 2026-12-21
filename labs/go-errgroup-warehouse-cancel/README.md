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

以上是 HTTP/1.1 直连实测。经单层 NGINX 的情况见下节。共享连接时另查[HTTP/2 取消隔离](#http2-isolation)。未覆盖实际浏览器、真实计费、跨机截止时间、购物车版本绑定和下单锁价。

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

<a id="http2-isolation"></a>

## 同一条 HTTP/2 连接上的两笔运费，怎样只取消旧询价？

**解决什么业务问题？** 旧地址的运费已经没用，东仓发出了金额却还没结束正文，西仓还没发响应头。另一笔结算共用连接，两个仓也都在等。要让旧任务停止，同时让有效询价拿到完整金额。即使随后重查成功，也要核对期间是否重连。

**建议怎么使用？** 复用 HTTP 客户端，给每次结算独立的取消范围。需要两仓都给出运费时，继续使用[两仓并查](#required-quotes)。HTTP/2 允许同一连接同时处理多个请求，业务代码仍须决定哪些请求一起取消。若本来只有 HTTP/1.1，原有按请求传递取消和总预算的做法仍有用。经过代理时先核对[代理是否传递断开](#proxy-abort)。

### 在项目中接入

```text
调用端  ── 1 条 TLS / HTTP/2 ──  结算服务  ── 1 条 TLS / HTTP/2 ──  仓库网关
          旧询价、并发询价、重查              每笔向东仓和西仓各发一次
```

1. **调用端**参照 [askH2](http2_test.go)，由一次查询的上下文创建 `http.NewRequestWithContext` 请求。换地址时只调用旧请求的取消函数。并发请求从各自的父上下文派生，不能沿用旧询价的取消信号，也不要为放弃一笔询价关闭共享 TCP 连接。
2. **结算服务**沿用 [CheckoutHandler](checkout.go)，从 `r.Context()` 设置本次总预算。[FetchQuotes](quotes.go) 每次新建 `errgroup.WithContext`，只把这一组的上下文传给两仓。必须读完并校验两份正文再相加。缺价时停止等待同组另一仓，返回 502。不能把缺价解释为 0 分。
3. **仓库网关**在请求处理器返回之前观察 `r.Context().Done()`，并把信号继续传给能取消的工作。处理器正常返回也会取消入站上下文，因此不能在返回之后才统计业务取消。示例用同一受信网关的两条仓库路径，按预设履约计划选择，禁止让调用方传任意上游地址。
4. **恢复**按最新地址重新发起只读询价，分别校验期限和金额。调用方还需用购物车版本或询价号过滤迟到结果。这里未接真实购物车，也未实现收费补偿。发送过的请求可能已经计费，只有明确允许重试才考虑[按预算补查](../../docs/scenarios/carrier-quote-deadline.md#budgeted-retry)。运单已提交却不知是否成功时要[按原单号对账](../../docs/scenarios/carrier-create-unknown.md)。

### 运行和业务核对

Go 1.26 及以上、[x/sync v0.25.0](go.mod)，无需外部网关、证书或账号。竞态检测需要本机编译器和 cgo。从仓库根执行下列命令。

```sh
go -C labs/go-errgroup-warehouse-cancel test -count=1 -v -run '^TestHTTP2QuoteIsolation$' .
go -C labs/go-errgroup-warehouse-cancel test -race -count=25 -run '^TestHTTP2QuoteIsolation$' .
```

[测试](http2_test.go)在两端分别启用 `httptest.Server.EnableHTTP2` 和 `StartTLS`。每一跳都让测试客户端最多建立一个到该主机的连接，并逐个检查请求的 HTTP 版本和 TLS 协商协议 `h2`。这个连接数上限用于验证，生产容量需另行评估。上限本身挡不住先断再连，所以还在 `ConnContext` 统计实际接受的连接总数。每组先等旧、新两笔共四个仓库请求同时在途，再触发故障。待取消范围核对完毕才放行另一笔。

| 触发动作 | 旧询价的结果 | 另一笔与后续重查 |
| --- | --- | --- |
| 调用方只取消旧请求 | 客户端得到 `context.Canceled`，没有 HTTP 状态。结算入口和旧单两仓都在各自处理器返回前观察到取消 | 另一笔仍在等，放行后 4900 + 5200 = 10100 分。重查 5300 + 显式 0 = 5300 分 |
| 旧单西仓返回 200 和 `{}` | 调用方保持连接，结算返回 502 和 `incomplete shipping quote`，只有旧单的东仓观察到取消 | 两次仍为 10100 分、5300 分。测试同时检查 200 和 502 都带 `Cache-Control: no-store` |

2026-12-21，macOS 26.5 arm64、Go 1.26.11、x/sync v0.25.0。以下为两组实际日志，省略测试文件行号。每组都要看到 3 次入口请求和 6 次仓库请求，各自只接受一个连接，且整组测试通过。

```text
buyer canceled old quote, checkout and both old warehouse requests canceled
live 4900+5200=10100; fresh 5300+0=5300
TLS h2: requests=3, accepted connections=1
TLS h2: requests=6, accepted connections=1
old west 200 {} -> checkout 502, only old east canceled
live 4900+5200=10100; fresh 5300+0=5300
TLS h2: requests=3, accepted connections=1
TLS h2: requests=6, accepted connections=1
```

独立对照中，误把并发请求绑定到旧上下文，另一笔的仓库也被取消。强制在重查前关闭入口空闲连接，金额仍正确，入口计数却变成 2，断言失败。去掉入站取消传递、退回 HTTP/1.1 或把缺价错误改成 200 也都被捕获。

两组在竞态检测下各重复 25 次通过。另回归原直连及 Node.js 22.16.0 经 NGINX 1.28.0 的 HTTP/1.1 用例。HTTP/2 测试使用同机 Go 客户端、结算服务、模拟两仓的真实 HTTP 服务和合成金额，未经过 NGINX。未抓取协议帧，未证明调用端已读完东仓发送的字节，也未测浏览器关页、跨机网络、真实计费或撤单。

[请求上下文源码](https://github.com/golang/go/blob/go1.26.11/src/net/http/request.go) · [连接回调](https://github.com/golang/go/blob/go1.26.11/src/net/http/server.go) · [测试服务实现](https://github.com/golang/go/blob/go1.26.11/src/net/http/httptest/server.go) · [上游 HTTP/2 示例](https://github.com/golang/go/blob/go1.26.11/src/net/http/httptest/example_test.go) · [连接池实现](https://github.com/golang/go/blob/go1.26.11/src/net/http/transport.go) · [errgroup 实现](https://github.com/golang/sync/blob/v0.25.0/errgroup/errgroup.go) · [Go HTTP 文档](https://pkg.go.dev/net/http@go1.26.11) · [errgroup 文档](https://pkg.go.dev/golang.org/x/sync@v0.25.0/errgroup) · [HTTP/2 规范第 6.4 节](https://www.rfc-editor.org/rfc/rfc9113.html)

## 官方资料

- [errgroup.WithContext](https://pkg.go.dev/golang.org/x/sync/errgroup#WithContext)
- [入站连接取消与出站 HTTP 请求](https://pkg.go.dev/net/http#Request.Context)
- [encoding/json 解码行为](https://pkg.go.dev/encoding/json#Unmarshal) · [errgroup 并行示例](https://github.com/golang/sync/blob/v0.25.0/errgroup/errgroup_example_md5all_test.go)
