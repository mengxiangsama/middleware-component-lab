# gocron + Go：库存快照任务忙时跳过重叠批次

仓库服务定期读取库存并生成可用量快照。遇到慢查询时，上一轮可能还没结束就到了下一轮。对于只保留最新库存快照的流程，可以配置 gocron 在同一个调度器中为该任务做单实例执行。任务仍在运行时，重叠的触发点会跳过，空闲后按后续计划继续运行。

## 接入项目

1. 创建 gocron 调度器，用 `DurationJob` 设定快照间隔，再把读取库存、计算和保存快照的函数作为 `NewTask` 传入。
2. 注册任务时加上 `WithSingletonMode(gocron.LimitModeReschedule)`。同一任务上一轮仍在执行时，这一轮不会排队补跑。
3. 通过 `WithMonitor` 接收任务状态。该策略跳过重叠批次时，上报 `singleton_rescheduled`。应用退出时调用 `Shutdown()` 关闭调度器。

注册方式和状态验证见 [singleton_test.go](singleton_test.go)。

## 本地验证

实测使用 Go 1.24.2、gocron v2.23.2。测试让调度器真实每 100 毫秒触发一次，使用 channel 保持首轮忙碌并观察调度器状态，完成两次实际快照后结束。

```bash
go -C labs/gocron-inventory-snapshot-singleton test -count=3 -v
```

| 检查 | 实测结果 |
| --- | --- |
| 首轮处理仍在进行 | 接下来的两次触发均上报 `singleton_rescheduled`，任务只进入一次 |
| 放开首轮任务 | 首次快照成功，后续正常触发也成功生成快照 |
| 最终保存结果 | 共保存两次，库存合计均为 17 件 |

## 官方参考

- [gocron v2.23.2 发布说明](https://github.com/go-co-op/gocron/releases/tag/v2.23.2)
- [gocron 单实例任务选项](https://pkg.go.dev/github.com/go-co-op/gocron/v2#WithSingletonMode)
- [gocron JobStatus](https://pkg.go.dev/github.com/go-co-op/gocron/v2#JobStatus)
