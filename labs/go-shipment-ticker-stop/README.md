# Go 定时发货对账：停 Ticker 不会让 Worker 退出

**解决什么问题？** 对账进程停机时，现有发货报表应保留，后台轮询也要结束。只调 `Ticker.Stop()`，在等 `ticker.C` 的 goroutine 仍不会收到关闭信号，进程可能一直等它退出。简单强停又没法确认下一版报告是否已发布。

**怎么使用？** 服务启动时给轮询器一个可取消的 `context.Context`；轮询用 `select` 同时等截止通知和下一次 tick，自己负责停止 ticker。停机先取消，再限时等待 worker 退出；把同一 context 传给检查与 I/O。示例只在检查完成时暴露候选；收到取消前候选还没验完，就保留上次发布。

1. **依赖与配置：** Go 标准库；周期必须大于零。小进程每次只跑一个检查。Ticker 可能丢掉来不及处理的 tick，不能把每次 tick 当作独立业务任务已执行。
2. **接入点：** [Run](poll.go) 在单 worker 内串行触发。调用方保留 cancel 和自己的退出通知，线上用进程停机信号触发取消；在数据源用支持 context 的 HTTP 或数据库调用。若读取代码忽略 context，外层 `select` 不能强制打断阻塞。
3. **业务边界：** 旧发布版本与候选分开。停机只阻止未完成的检查，不能承诺撤销已经提交的发布；发布与取消竞争、重复补跑、跨进程去重需要另有发布记录与规则。

从样例目录运行（不需第三方依赖）：

```bash
cd labs/go-shipment-ticker-stop
GOTOOLCHAIN=local GOPROXY=off GO111MODULE=off go test -count=3 -timeout 12s -v
GOTOOLCHAIN=local GOPROXY=off GO111MODULE=off go test -race -count=1 -timeout 12s -v
```

2026-12-20，OpenAI 管理 Linux x86_64，Go 1.27.5。真实 ticker 停止后没有发送或关闭通知；另两组用例分别验证检查进行中取消、首次 tick 前取消。进行中取消后 worker 退出，未发布候选 v2，只留 v1。普通测试三次、竞态检测一次；检查适配器为受控内存夹具，不含真实数据库、Kubernetes 关停、多 Worker 或持久发布。

依据：[Go time.Ticker.Stop](https://pkg.go.dev/time#Ticker.Stop) · [Go 源码](https://github.com/golang/go/blob/go1.27.5/src/time/tick.go) · [Go context](https://pkg.go.dev/context)。
