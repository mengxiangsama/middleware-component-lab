# Go singleflight + HTTP 合并热点商品查价

## 在项目中解决什么问题

热点商品的缓存刚失效时，同一个 API 实例可能同时收到多个查价请求。让它们按商品键共享一次 HTTP 回源，可以减少上游收到的重复请求。Go 的 `singleflight.Group` 负责合并在途调用，`net/http` 负责向价格服务查询。每个调用方可以单独停止等待，共享请求按自己的超时结束。

先约定[单价正文上限](#quote-size)。上游可以回显货号时，优先用[要求回显 SKU 的加载器](#sku-echo)，避免相同档位下串价。

## 怎么使用

1. 准备 Go 1.24，加入 `golang.org/x/sync v0.19.0`。在同一进程中复用一个 `PriceLoader`，给它传入 HTTP Client、价格接口地址和回源超时。[模块依赖](go.mod) · [Go 包文档](https://pkg.go.dev/golang.org/x/sync@v0.19.0/singleflight)
2. 仅当上游对所有访客返回相同价格且没有报价档字段时用 `loader.Load(ctx, sku)`。分档服务改用 [LoadScoped](#legacy-quote-scope)。在加载器内部，对商品键调用 `Group.DoChan`，共享函数发出 `GET /price?sku=SKU-101` 并解析 `priceCents`。如果价格也取决于币种或租户，商品合并键应包含这些决定结果的字段。[加载器代码](price.go)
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

<a id="legacy-quote-scope"></a>
## 游客没传会员档，为什么仍拿到了会员零元价？

[盲盒列表](../../docs/scenarios/box-list-price-view.md#legacy-quote-scope)可能沿用旧的单价入口。合并键里没有会员档，配置的请求地址却预置了 `segment=member`，或者上游已开始返回会员报价。旧代码会把 0 分当成成功结果。修复位置在 [fetchPrice](price.go)，进入共享结果前同时检查请求和回包。

| 接入方式 | 调用及失败处理 |
| --- | --- |
| 全站固定价格，接口没有分档 | 用 `Load(ctx, sku)`。地址只要带 segment 参数就拒绝发请求，响应出现 segment 字段也拒绝，即使值是 public 或 null。 |
| 有会员档的列表，包括游客访问 | 业务服务核实资格后用 `LoadScoped(ctx, sku, "public")` 或可信的 member 档。同名预设参数全部替换为一个可信值，响应必须回显同档。 |

这是接口约定收紧。已有服务若返回 public 字段值，先迁移调用方。错档时上层显示暂不可报价，不能把错误返回值 0 当免费，也不要自动换档重试。修正配置或响应后重新查询。若上游按会话暗中定价又不回显范围，旧接口无法识别，应停用它。

2026-12-24 在 macOS 26.5 arm64、Go 1.24.2、x/sync v0.19.0 上执行上方分档测试命令和 go vet。[回环 HTTP 用例](audience_test.go)修复前在会员预设和会员回包两种情况下均记录 `legacy cents=0 err=<nil> HTTP=1`。修复后全套带竞态检测跑 10 次通过。

| 用例 | 关键输出 |
| --- | --- |
| member-default、duplicate-default | `accepted=false HTTP=0` |
| member-response、null-response、public-response | `accepted=false HTTP=1` |
| legacy 无档报价 | `accepted=true HTTP=1`，核对 1050 分 |
| TestScopedPriceReplacesPresetSegments | `one public segment, currency=CNY, cents=1050` |

同档合并、异档隔离、取消等待和后续回源回归通过。只测单进程和合成报价，未验证真实鉴权、代理或多租户。[合并实现](https://raw.githubusercontent.com/golang/sync/v0.19.0/singleflight/singleflight.go) · [查询参数](https://pkg.go.dev/net/url) · [回环示例](https://raw.githubusercontent.com/golang/go/go1.24.2/src/net/http/httptest/example_test.go) · [JSON 解码](https://pkg.go.dev/encoding/json)

<a id="quote-body"></a>
## 游客看到 0 分，原始报价出现两次档位怎么办？

若接口约定一次只返回一个价格对象，在 [PriceLoader.fetchPrice](price.go) 内先调用 decodePrice，再把结果交给 singleflight。只把正文解到结构体，后一个字段可能覆盖前一个，单次 Decode 也可能读完第一份报价就返回。见[列表报价选型](../../docs/scenarios/box-list-price-view.md#quote-body)。

- 例如 `{"segment":"member","segment":"public","priceCents":0}` 应报错。按解码后的顶层键判重，priceCents 和 segment 必须采用约定大小写。保留原有的非负整数分和档位核对。对象后只接受空白及 EOF。允许无关扩展字段，不检查嵌套业务语义。
- 接入前让上游确认字段拼写和单对象契约。等到响应结束可能增加等待，沿用共享请求超时。若已有代理在前面重写了 JSON，需在第一次解析时做检查。示例没有限制响应字节数。
- 先检查 error，再使用金额。错档或内容冲突时不写缓存、不换档，不能把错误零值当免费。同键在途请求共享结果，调用方可取消等待。修复后新请求可重新查询，不会自动补发。需要验证资格时仍由服务端决定档位。

在仓库根进入模块，按 [HTTP 用例](response_test.go) 核对。

```sh
cd labs/go-singleflight-price
go test -mod=readonly -race -count=1 -v -run TestAmbiguousQuoteRecovery ./...
go test -mod=readonly -race -count=10 -timeout=65s ./...
go vet -mod=readonly ./...
```

2026-12-26，macOS 26.5 arm64、Go 1.24.2、x/sync v0.19.0。重复档位、重复金额、转义后同名、档位键大小写变体、第二个对象和无档报价后附带多余文本六例，修复前均为 `accepted ambiguous cents=0`，修复后均为 `rejected then recovered cents=1050 HTTP=2`。全套竞态检测十轮及 vet 通过。异常回包逐例串行，原并发合并与取消用例另跑。使用本地合成报价，未接生产鉴权或代理。

[Go 解码实现](https://raw.githubusercontent.com/golang/go/go1.24.2/src/encoding/json/decode.go) · [Token 示例](https://raw.githubusercontent.com/golang/go/go1.24.2/src/encoding/json/example_test.go)

<a id="sku-echo"></a>
## 游客查的是 0012，却收到商品 12 的零元报价怎么办？

在共享结果交给等待者之前，核对回包顶层 sku。合并键隔离请求，无法发现上游串货号。若接口保证回显，服务启动时按固定报价来源复用 [NewSKUPriceLoader](price.go)，例如：

```go
loader := NewSKUPriceLoader(client, endpoint, 3*time.Second)
cents, err := loader.LoadScoped(ctx, "0012", "public")
```

- 无分档的服务仍调用 Load。档位必须由服务端核实。示例以原始字符串精确匹配，保留前导零，货号不接受空白串或 Unicode 替换字符。全数字货号也必须回显字符串。解码时拒绝大小写变体、重复键、null、数字和不同货号。
- 老服务可继续用 NewPriceLoader，允许缺少 sku，但只要返回该字段就必须匹配。缺少回显时不能证明商品身份。两种加载器有独立的合并组。多租户、币种或地区不同价时还需按维度隔离。
- err 非空时不能展示或缓存返回的零值。上游修复后在请求预算内按原商品和档位重查，不降级到宽松模式。合法回显且金额为 0 时正常展示。只读查价无需补偿，支付前另核成交价。

2026-12-29，macOS 26.5 arm64、Go 1.24.2、x/sync v0.19.0。在仓库根执行：

```sh
go -C labs/go-singleflight-price test -v -run 'TestQuoteSKU|TestStrictQuote'
go -C labs/go-singleflight-price test -race -count=10 ./...
go -C labs/go-singleflight-price vet ./...
```

[回环 HTTP 对照](sku_test.go)的七个输入中，修复前六个错误接受零价，转义重复键已有拦截。修复后七个都输出 `rejected then recovered SKU=0012 cents=1050 HTTP=2`。另验严格模式无档报价缺失货号被拒、正确零价通过，原并发合并与取消回归十轮及 vet 通过。异常回包逐例串行，未联调生产鉴权、代理和缓存。

[上游合并实现](https://github.com/golang/sync/blob/v0.19.0/singleflight/singleflight.go) · [盲盒列表报价选型](../../docs/scenarios/box-list-price-view.md#sku-echo)

<a id="quote-size"></a>
## 单价响应分块传输或解压后过大

在 [fetchPrice](price.go) 收到 HTTP 200 后限制交给 JSON 解码器的字节数。示例约定整个单价正文最多 65536 字节，包括扩展字段与尾部空白。上线前按接口契约调整 maxQuoteBytes。旧实现会接受超出一字节的零价和携带大扩展字段的压缩零价。

使用 [io.LimitedReader](https://pkg.go.dev/io#LimitedReader) 多读一个字节，结合原有的尾部 EOF 检查，避免把截断位置当成结束。无需依赖 Content-Length。[Go 默认传输层](https://github.com/golang/go/blob/go1.24.2/src/net/http/transport.go) 自动解压 gzip 时，这里限制的是解压后的正文。自行协商压缩时须将限制放到解压之后。此值不代表进程内存或网络流量的硬上限。

调用方先判断错误，再使用分值。同键等待者共享本次调用，失败不写价；服务恢复后可按剩余时限重查，持续超限应修正上游，不循环重试。无持久写入需要补偿。

```sh
go -C labs/go-singleflight-price test -v -run TestQuoteBodyBudget
go -C labs/go-singleflight-price test -race -count=10 ./...
go -C labs/go-singleflight-price vet ./...
```

2026-12-30，macOS 26.5 arm64、Go 1.24.2、x/sync v0.19.0。[回环服务](limit_test.go)固定货号 0012、公开档，分别验证合法零价、分块超限和 gzip 扩展字段。后两组各重新请求一次，返回 1050 分。全模块测试、十轮竞态检测及 vet 通过。

```text
65536 bytes accepted: 0 cents
chunked rejected then recovered: 1050 cents, HTTP=2
gzip rejected then recovered: 1050 cents, HTTP=2
```

未测多实例、真实代理和超限时的并发等待。返回[列表查价](../../docs/scenarios/box-list-price-view.md#quote-size)。
