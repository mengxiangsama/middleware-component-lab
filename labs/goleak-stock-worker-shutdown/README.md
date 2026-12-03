# goleak + Go：检测库存 Worker 退出后残留的 goroutine

临时盘点任务启动后台 Worker 接收库存变化。调用方结束后，如果 Worker 还阻塞在输入 channel，每轮任务都可能留下一个 goroutine。Go 的 `context` 用于通知 Worker 退出，goleak 在测试中检查退出后的 goroutine 栈，帮助定位遗漏的收尾步骤。

## 接入项目

1. 调用方创建可取消的 context，启动 [`RunStockWorker`](worker.go)，并保留 Worker 退出时会关闭的 `done` channel。Worker 等待库存事件的同时监听 `ctx.Done()`。回调收到同一个 context，可继续传给数据库或 HTTP 调用。
2. 结束任务时先调用 `cancel()`，再等待 `done`，确保调用方获知 Worker 已退出。
3. 单独验证退出路径时，在启动 Worker 前用 `goleak.IgnoreCurrent()` 记录已有 goroutine，退出后用 `goleak.Find(baseline)` 检查是否有新 goroutine 残留。也可以像示例一样，用 `goleak.VerifyTestMain(m)` 在整个测试包运行结束后统一检查。

## 本地验证

实测使用 Go 1.24.2 和 goleak v1.3.0。测试通过 channel 确认 Worker 已处理库存更新，再检查取消前后两种状态。

```bash
go -C labs/goleak-stock-worker-shutdown test -count=1 -v
```

| 检查 | 实测结果 |
| --- | --- |
| Worker 接收库存更新 | `warehouse-sku-101` 的盘点结果为 17 件 |
| 调用方遗漏停止步骤 | goleak 报告还在等待输入的 `RunStockWorker` |
| 取消并等待 Worker 退出 | `done` 关闭，goleak 检查通过 |

## 官方参考

- [goleak v1.3.0](https://github.com/uber-go/goleak/releases/tag/v1.3.0)
- [goleak API](https://pkg.go.dev/go.uber.org/goleak)
- [Go Context 并发模式](https://go.dev/blog/context)
