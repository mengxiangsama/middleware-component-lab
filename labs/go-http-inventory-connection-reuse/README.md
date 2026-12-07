# Go net/http：为什么只查库存状态，却每次新建 TCP 连接？

**解决什么问题？** 库存探针只关心状态头，却发了 GET，拿到 200 就直接关闭响应体。在 HTTP/1.1 上，Go Transport 通常不能把没有读到 EOF 的连接放回连接池，本来应该复用的请求出现额外握手。

**怎么使用？** 如果对端明确支持且业务所需信息都在响应头，优先用 HEAD。必须用 GET 时，已知小响应可在总体时限与字节上限内读到 EOF，再关闭 body；超上限、超时或读失败时关闭并放弃复用，不为了省一次握手而无限读取。正常库存查询不能仅凭 200 或这个演示的头部替代对数量和 SKU 的业务校验。

## 最小用法

复用同一个 `http.Client` 和 Transport。用 `Client.Timeout`（或请求上下文）覆盖读取；不按请求创建新的客户端及连接池。

```go
n, err := io.Copy(io.Discard, io.LimitReader(resp.Body, maxBytes+1))
closeErr := resp.Body.Close()
if err != nil || closeErr != nil || n > maxBytes {
    // 响应未在预算内完整消费，不交给业务，也不强求本次连接复用。
}
```

这里的复制只是“状态探针不使用正文”的场景。消费实际库存 JSON 时，应用应在同样的大小、耗时上限内解析并核对响应，而不是无条件丢弃。

## 运行和核对

用 Go 1.26 或兼容更新版本，无外部模块。测试用真实 `net/http` 客户端和回环 HTTP/1.1 源站返回 64 KiB 的 GET 正文；HEAD 支持同样的状态头但没有正文。

```sh
go test -count=5 -v ./labs/go-http-inventory-connection-reuse/verify_test.go
```

| 对照两次请求 | 客户端 GotConn 观察 | 源站接受连接 |
| --- | --- | ---: |
| GET 拿到头即 Close | 第二次未复用 | 2 |
| GET 有界读取到 EOF 后 Close | 第二次复用 | 1 |
| HEAD，无正文 | 第二次复用 | 1 |

正向组还核对两次探针都拿到库存就绪头和预期长度。只测一次代理都没有的 HTTP/1.1 回环环境，不测 HTTP/2、服务端主动关连接、外部库存服务或连接池最大并发。

参见 [net/http Client.Do](https://pkg.go.dev/net/http#Client.Do)、[GotConnInfo](https://pkg.go.dev/net/http/httptrace#GotConnInfo) 和 [Go HTTP Transport 源码](https://github.com/golang/go/blob/go1.26.2/src/net/http/transport.go)。
