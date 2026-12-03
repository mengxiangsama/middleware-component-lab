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
