# Go x/time/rate 为承运商询价预约和归还额度

## 在项目中解决什么问题

一个询价 worker 有多条待处理的只读请求，承运商账户限制每秒调用一次。被暂时限流的任务可以预约一个后续时刻，但如果预约来不及赶上任务截止时间，或任务在请求发出前被取消，就要把用不到的额度还给限流器。Go 的 `golang.org/x/time/rate` 在应用进程内维护令牌桶，worker 决定什么时候执行或取消预约。[rate API](https://pkg.go.dev/golang.org/x/time@v0.14.0/rate)

## 怎么接入

1. 每个承运商账户复用一个 `rate.Limiter`。实验用 `rate.NewLimiter(1, 1)`，表示平均每秒补充一个令牌、桶容量为 1，因此新桶允许立即执行一笔请求。[NewLimiter](https://pkg.go.dev/golang.org/x/time@v0.14.0/rate#NewLimiter)
2. 用 `ReserveN(now, 1)` 预约一次询价，通过 `DelayFrom(now)` 得到要等多久。[ReserveQuote](reservation.go) 判断预约是否晚于任务截止时间，超过即用 `CancelAt(now)` 取消。预约通过后，调用方可以按等待时长安排请求。[ReserveN](https://pkg.go.dev/golang.org/x/time@v0.14.0/rate#Limiter.ReserveN)
3. 已接受的任务在预约时刻前取消时，用实际取消时间调用 `CancelAt`，让同一个限流器尽可能归还额度。恢复量取决于其间是否已有其他预约。每个进程维护自己的令牌桶。[CancelAt](https://pkg.go.dev/golang.org/x/time@v0.14.0/rate#Reservation.CancelAt)

## 怎么运行和验证

使用 Go 1.24。从仓库根目录运行。

```sh
cd labs/go-rate-carrier-reservations
go test -mod=readonly -count=1 -v ./...
```

[测试](reservation_test.go)先用掉桶中第一个可立即使用的令牌，然后给真实限流器传入固定时间，核对后续预约的等待时间。

| 操作 | 核对结果 |
| --- | --- |
| 某任务只剩 500 毫秒，预约要求等 1 秒，随即取消 | 之后的任务仍只等 1 秒 |
| 对照组保留原来的预约 | 之后的任务要等 2 秒 |
| 预约了 1 秒后的请求，在提交预约后 250 毫秒取消 | 下一笔从取消时刻起等 750 毫秒，仍赶得上原来 1 秒的发送时刻 |

在 Go 1.24.2、x/time v0.14.0 上实测通过。v0.14.0 的 Go 模块要求为 1.24.0。[x/time v0.14.0 go.mod](https://go.googlesource.com/time/+/refs/tags/v0.14.0/go.mod)

<a id="dispatch"></a>
## 排队能赶上发送时间，来不及等报价怎么办？

在单进程询价 worker 出站前调用 [DispatchQuote](dispatch.go)。若只约束最晚开始时间，可直接用上面的 ReserveQuote。若要在页面超时前拿到响应，从请求截止时间扣除为下游保留的耗时，再预约。预算应参考实际请求延迟和回包处理成本，不能保证供应商按时响应。

```go
// limiter 在账号初始化时创建并复用。send 用传入的上下文发起一次只读请求。
err := DispatchQuote(ctx, limiter, 3*time.Second, send)
```

- 传有截止时间的上下文和正预算。预约太晚返回 ErrBudget，页面可提示暂时无法报价。排队被取消时尽早归还预约，后续已有预约时未必能全额归还。唤醒后再查取消状态与剩余时间，过时令牌不保证返还。
- 发送使用原上下文，不能用排队截止时间限制整个 HTTP 响应。发送后即使超时也不返还额度。若重试需再次准入，仍受原截止时间限制。回调本身要限制重定向与重试，不应用于创建运单。
- 多实例各自有桶，无法保证共享账号总额。参见[共享限流与单次发送](../../docs/scenarios/quote-request-quota.md#outbound-attempt)。

仓库根执行[回环测试](dispatch_test.go)，需要 Go 1.24，竞态检测另需支持的平台和 C 编译器。

```sh
go -C labs/go-rate-carrier-reservations test -mod=readonly -count=1 -v ./...
go -C labs/go-rate-carrier-reservations test -mod=readonly -count=1 -v -race ./...
go -C labs/go-rate-carrier-reservations vet -mod=readonly ./...
```

2026-12-30，macOS 26.5 arm64、Go 1.24.2、x/time v0.14.0。普通与竞态模式各三项通过，vet 通过。测试桶每 5 秒补一个令牌，首个已用。真实等待中观察到预约再取消，下一笔在原时段收到 1250 分。以下 HTTP 数为本机服务累计收件次数。

```text
slot 5s, deadline 6s, response budget 3s: rejected, HTTP=0
pending quote canceled: reservation returned, HTTP=0
next quote: HTTP=1, cents=1250
```

未接真实承运商，未验跨进程计费或调度长停顿。[预约实现](https://github.com/golang/time/blob/v0.14.0/rate/rate.go) · [Go 上下文](https://pkg.go.dev/context#WithDeadline)
