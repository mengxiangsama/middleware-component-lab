# Go errgroup 在并行报价失败时取消其余请求

报价服务需要东仓和西仓都返回价格，才能为拆单给出总价。一家返回错误后，本次报价可以立即进入失败处理，仍在等待的另一笔 HTTP 查询也应停止。Go 的 `errgroup.WithContext` 可以把同一项业务的多个并行请求挂到同一个可取消的上下文。

| 组件 | 在项目中的用法 |
| --- | --- |
| 报价入口 | 传入父请求的 context 和统一超时，调用 [FetchQuotes](quotes.go) 同时查多个仓库。 |
| `golang.org/x/sync/errgroup` | 等待各并行任务。首个明确错误会取消派生 context，并成为 `Wait()` 的返回错误。 |
| Go `net/http` | 每个请求通过 `NewRequestWithContext` 绑定派生 context。仓库的业务处理可观察 HTTP 请求被取消。 |

## 接入步骤

1. 引入 `golang.org/x/sync v0.25.0`，用 `errgroup.WithContext(ctx)` 创建一组属于本次报价的任务。
2. 对每个仓库用同一个派生 context 构造 HTTP 请求。错误应包含仓库名称，成功的数据可以写入各自的结果位置。
3. 等待 `group.Wait()`。当前业务要求所有仓库报价同时有效，因此成功时返回完整报价，失败时返回首个错误。在调度端和 HTTP 客户端设置可接受的截止时间。

## 运行与验证

需要 Go 1.26 或更高版本。示例在 Go 1.26.11 上实测，两个仓库使用本机临时 HTTP 服务。

```sh
go -C labs/go-errgroup-warehouse-cancel test -count=3 -v
```

| 场景 | 实测结果 |
| --- | --- |
| 东仓开始等待后，西仓返回 HTTP 503 | 报价接口返回西仓错误且无组合结果。东仓的真实 HTTP 请求处理器观察到自己的 context 被取消。 |
| 两个仓库都成功 | 按输入顺序返回 4900 分、5200 分。 |

在独立检出中复跑测试，也运行了 `go vet` 和 `go test -race`。

## 官方资料

- [errgroup.WithContext](https://pkg.go.dev/golang.org/x/sync/errgroup#WithContext)
- [Go HTTP 请求与 Context](https://pkg.go.dev/net/http#NewRequestWithContext)
