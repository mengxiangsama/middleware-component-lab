# Zap 对重复承运商超时日志做分时采样

承运商接口暂时出现大量相同的超时时，Go 报价服务可以保留每段时间的头几条，再按固定间隔保留部分后续日志。这样集中日志仍有样本，能看到仓库等结构化字段。需要统计全部请求的指标可在报价代码中单独计数。

| 组件 | 在项目中的用法 |
| --- | --- |
| 报价服务 | 用固定消息文本记录超时，把仓库、请求号等变化内容写成结构化字段。 |
| Zap `zapcore.NewSamplerWithOptions` | 将输出 Core 包在采样器内，以日志级别和消息文本为采样维度，每秒放行前两条，之后每三条放行一条。 |
| 日志采集与指标 | 采集放行的 JSON。可用 `SamplerHook` 记录采样决定的数量。需完整保存的记录按应用要求单独写入。 |

## 接入步骤

1. 引入 `go.uber.org/zap v1.28.0`，创建 JSON 编码器与输出 Core。
2. 使用 `zapcore.NewSamplerWithOptions(core, time.Second, 2, 3)` 得到采样 Core，再传给 `zap.New`。保持消息文本稳定，让重复事件进入同一采样组，仓库等字段仍写进已放行的记录。
3. 若需要观察采样数量，可设置 `zapcore.SamplerHook`，按 `LogSampled` 与 `LogDropped` 累计。示例使用可控时间，推进超过一秒后验证同组重新保留前几条。

## 运行与验证

在仓库根目录用 Go 1.24.2 或更高版本运行。

```sh
go -C labs/zap-carrier-log-sampling test -count=3 -v
```

[测试](sampling_test.go) 用实际 JSON 编码器，逐条解析写出的日志，核对字段和采样回调。

| 输入 | 实际放行 |
| --- | --- |
| 同一秒内 8 条 WARN `carrier timeout`，交替传入东西仓 | 第 1、2、5、8 条，已写出的记录都保留原仓库字段。 |
| 一条同文本 ERROR，或一条不同文本的 WARN | 两条都写出，各自在自己的采样组。 |
| 推进 1.1 秒后再次记录 WARN 超时 | 写出，进入新窗口。 |

总共提交 11 条，输出 7 条，采样回调记录 4 条丢弃。

## 官方资料

- [zapcore 采样 API](https://pkg.go.dev/go.uber.org/zap/zapcore#NewSamplerWithOptions)
- [Zap 1.28.0 发布说明](https://github.com/uber-go/zap/releases/tag/v1.28.0)
